"""CAN node that acknowledges good frames: 500 kbit/s at the real 60 MHz clock.

Oracle: an independent Python CAN transmitter (own stuffing, own CRC-15, bit clock with a ppm error) on a wired-AND
bus with the chip's TXD. The transmitter samples every bit at 75 % of the bit time, the way a CAN controller does, so
the ACK slot, the ACK delimiter and the CRC delimiter are judged from the transmitter's side. sigrok's ``can``
decoder reads the same resolved bus."""
import pytest

from fw_helpers import Bench, build, fw_source
from polyglot.asm import assemble
from polyglot.trace import have_sigrok, sigrok, write_vcd
from test_fw_can_rx import bits_of, crc15, frame_bits

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
BIT = 120                                        # clks at 500 kbit/s and 60 MHz


class CanBus:
    """Wired-AND of one transmitter (a schedule of (clk, level)) and the node's TXD (P0, RXD = P8)."""

    def __init__(self, events):
        self.ev, self.i, self.tx, self.node, self.bus = events, 0, 1, 1, 1

    def __call__(self, b, cycle):
        while self.i < len(self.ev) and self.ev[self.i][0] <= cycle:
            self.tx = self.ev[self.i][1]
            self.i += 1
        self.node = b.pin(0) if b.driven(0) else 1
        self.bus = self.tx & self.node
        b.set_in(8, self.bus)


def schedule(frames, start, ppm=0, gap_bits=0):
    """Events for ``frames`` (wire bit lists, trailers included) and for each frame the clk of its first bit."""
    ev, starts, t = [(0, 1)], [], float(start)
    bit = BIT * (1 + ppm * 1e-6)
    for bits in frames:
        starts.append(t)
        for v in bits:
            ev.append((round(t), v))
            t += bit
        t += gap_bits * bit
    return ev, starts, t, bit


def wire_of(ident, data=b"", **kw):
    """Wire bits of a frame as the transmitter sends them, with a recessive ACK slot, and the index of the ACK slot."""
    body, wire = frame_bits(ident, data, ack=False, **kw)
    return wire, len(wire) - 13 + 1


def run(frames, ppm=0, gap_bits=0, source=None, extra=3000):
    prog = build("can_ack_node.pasm") if source is None else assemble(source)
    b = Bench()
    bus = CanBus([(0, 1)])                      # nets are recorded from clk 0 (the VCD starts on an idle bus)
    b.devices.append(bus)
    for n in ("tx", "node", "bus"):
        b.add_net(n, (lambda n: lambda b: getattr(bus, n))(n))
    b.load(0, prog, rx_ring=(0, 64))
    b.host.start(1)
    ev, starts, end, bit = schedule(frames, b.host.cycle + 3000, ppm, gap_bits)
    bus.ev, bus.i = ev, 0
    b.run(end - b.host.cycle + extra)
    b.starts, b.bit, b.bus_model = starts, bit, bus
    return b


def dominant_intervals(rec, net, end):
    out, low = [], None
    for c, v in rec.changes[net]:
        if v == 0 and low is None:
            low = c
        elif v == 1 and low is not None:
            out.append((low, c))
            low = None
    if low is not None:
        out.append((low, end))
    return out


def ack_window(b, k, ack_idx):
    """(start, end) clks of the k-th frame's ACK slot on the transmitter's clock."""
    s = b.starts[k] + ack_idx * b.bit
    return s, s + b.bit


def node_drives(b):
    return dominant_intervals(b.rec, "node", b.host.cycle)


CASES = [
    (0x123, b""),
    (0x7FF, b"\xff" * 8),
    (0x000, b"\x00" * 8),
    (0x42A, b"\xde\xad\xbe\xef"),
    (0x555, b"\x55\xaa\x01"),
    (0x001, b"\x80"),
]


def check_acked(b, k, ack_idx, early=0.06, late=0.30, release=0.20):
    """The node drove dominant exactly once, in this frame's ACK slot: from the start of the slot (within ``early`` of a
    bit before it, ``late`` after it) to the start of the ACK delimiter (within ``release`` of a bit after it), and the
    transmitter sees dominant at 75 % of the ACK slot and recessive at 75 % of the CRC and ACK delimiters."""
    s, e = ack_window(b, k, ack_idx)
    mine = [(a, z) for a, z in node_drives(b) if s - BIT <= a <= e + BIT]
    assert len(mine) == 1, (k, mine, (s, e))
    a, z = mine[0]
    assert s - early * BIT <= a <= s + late * BIT, ("ACK starts", a - s)
    assert e - 0.1 * BIT <= z <= e + release * BIT, ("ACK ends", z - e)
    rec = b.rec
    assert rec.level_at("bus", round(s + 0.75 * b.bit)) == 0, "ACK slot not dominant at 75 %"
    assert rec.level_at("bus", round(s - 0.25 * b.bit)) == 1, "CRC delimiter not recessive at 75 %"
    assert rec.level_at("bus", round(e + 0.75 * b.bit)) == 1, "ACK delimiter not recessive at 75 %"
    return a - s, z - e


@pytest.mark.parametrize("ident,data", CASES)
def test_good_frames_are_acknowledged_in_the_ack_slot(ident, data):
    wire, ack_idx = wire_of(ident, data)
    b = run([wire])
    check_acked(b, 0, ack_idx)
    assert len(node_drives(b)) == 1


def test_node_never_drives_outside_the_ack_slot():
    frames = [wire_of(0x2AA, b"\x12\x34")[0], wire_of(0x15, b"")[0]]
    b = run(frames)
    drives = node_drives(b)
    assert len(drives) == 2
    for k, (a, z) in enumerate(drives):
        s, e = ack_window(b, k, len(frames[k]) - 13 + 1)
        assert s - 0.1 * BIT <= a and z <= e + 0.3 * BIT


# ---- frame variety: extended, remote, DLC above 8, stuff bit after the last CRC bit -------------------------
def custom(ident, data=b"", dlc=None, rtr=0, ext_id=None, crc_xor=0):
    """Wire bits (ACK slot recessive) and ACK slot index of a frame with a free DLC field."""
    from test_fw_can_rx import stuff
    dlc = len(data) if dlc is None else dlc
    if ext_id is None:
        body = [0] + bits_of(ident, 11) + [rtr, 0, 0] + bits_of(dlc, 4)
    else:
        body = [0] + bits_of(ident, 11) + [1, 1] + bits_of(ext_id, 18) + [rtr, 0, 0] + bits_of(dlc, 4)
    for byte in data:
        body += bits_of(byte, 8)
    body += bits_of(crc15(body) ^ crc_xor, 15)
    wire = stuff(body) + [1, 1, 1] + [1] * 10
    return wire, len(wire) - 13 + 1


VARIETY = {
    "base_remote_dlc0": lambda: custom(0x2F1, rtr=1),
    "base_remote_dlc5": lambda: custom(0x2F1, rtr=1, dlc=5),
    "ext_data": lambda: custom(0x1AB, b"\x12\x34\x56", ext_id=0x2CDEF),
    "ext_remote": lambda: custom(0x1AB, ext_id=0x2CDEF, rtr=1, dlc=3),
    "ext_empty": lambda: custom(0x7FF, ext_id=0x3FFFF),
    "ext_all_zero": lambda: custom(0x000, b"\x00" * 8, ext_id=0x00000),
    "dlc_9_is_8_bytes": lambda: custom(0x321, b"\xa5" * 8, dlc=9),
    "dlc_15_is_8_bytes": lambda: custom(0x321, bytes(range(8)), dlc=15),
    "dlc_8_all_ones": lambda: custom(0x7FF, b"\xff" * 8, dlc=8),
}


@pytest.mark.parametrize("name", list(VARIETY))
def test_frame_variety_is_acknowledged(name):
    wire, ack_idx = VARIETY[name]()
    b = run([wire])
    check_acked(b, 0, ack_idx)
    assert len(node_drives(b)) == 1


def stuff_after_crc(level):
    """A frame whose last five CRC bits are equal (``level``), so a stuff bit sits between the CRC and its delimiter."""
    for ident in range(0x800):
        wire, ai = custom(ident)
        st = wire[:ai - 1]
        if st[-1] != st[-2] and st[-6:-1] == [level] * 5:
            return ident
    raise AssertionError


@pytest.mark.parametrize("level", [0, 1])
def test_stuff_bit_after_the_last_crc_bit_moves_the_ack_one_bit_later(level):
    ident = stuff_after_crc(level)
    wire, ack_idx = custom(ident)
    body = wire[:ack_idx - 1]
    assert body[-1] != body[-2] and body[-6:-1] == [level] * 5, "frame does not end in a stuff bit"
    b = run([wire])
    check_acked(b, 0, ack_idx)


# ---- not acknowledged: bad CRC, stuff error; the node recovers for the next frame --------------------------------
def test_bad_crc_is_not_acknowledged_and_the_next_frame_is():
    bad, _ = custom(0x321, b"\x01\x02", crc_xor=0x0010)
    good, ai = custom(0x322, b"\x03")
    b = run([bad, good])
    drives = node_drives(b)
    assert len(drives) == 1
    check_acked(b, 1, ai)


def test_stuff_error_is_not_acknowledged_and_the_next_frame_is():
    wire, _ = custom(0x000, b"\x00")
    bad = list(wire)
    i = next(k for k in range(1, len(bad)) if bad[k] != bad[k - 1] and bad[k - 5:k] == [bad[k - 1]] * 5)
    bad[i] = bad[i - 1]
    good, ai = custom(0x7F0, b"\x07")
    b = run([bad, good])
    assert len(node_drives(b)) == 1
    check_acked(b, 1, ai)


@pytest.mark.parametrize("bit", [14, 20, 33])
def test_one_flipped_bit_anywhere_in_the_frame_is_not_acknowledged(bit):
    """A transmission error flips a bit on the wire: whatever it does (CRC error, stuff error, wrong length), the
    frame is not acknowledged, and the node is back for the next one."""
    wire, ai = custom(0x2A5, b"\x3c\xc3")
    bad = list(wire)
    bad[bit] ^= 1
    good, ai2 = custom(0x15, b"\x99")
    b = run([bad, good])
    ack = [d for d in node_drives(b) if d[0] < b.starts[1]]
    assert ack == [], ack
    check_acked(b, 1, ai2)


def test_back_to_back_frames_at_the_minimum_intermission():
    frames, idx = zip(*[custom(0x100 + i, bytes([i]) * (i % 5)) for i in range(5)])
    b = run(list(frames))
    for k, ai in enumerate(idx):
        check_acked(b, k, ai)
    assert len(node_drives(b)) == 5


# ---- bit-clock tolerance ----------------------------------------------------------------------------------
WORST = [custom(0x000, b"\x00" * 8), custom(0x7FF, b"\xff" * 8),
         custom(0x3A5, b"\x0f\xf0\x33\xcc\x5a\xa5\x69\x96"), custom(0x1F0, b"\xf8\x07\xf8\x07\xc3\x3c\x80\x7f")]


@pytest.mark.parametrize("ppm", [-20000, -15800, -5000, 5000, 15800, 20000])
def test_bit_clock_tolerance_over_worst_case_frames(ppm):
    """+-1.58 % is the whole CAN 2.0 oscillator budget; the node is checked to +-2 %. Measured band on the worst frame:
    about -2.3 % to +2.1 % (positive = slow transmitter)."""
    frames = [w for w, _ in WORST]
    b = run(frames, ppm=ppm)
    for k, (_, ai) in enumerate(WORST):
        check_acked(b, k, ai, early=0.10, late=0.35, release=0.25)


# ---- sigrok can decoder on the resolved bus ---------------------------------------------------------------------
@needs_sigrok
@pytest.mark.parametrize("name", ["base", "ext"])
def test_sigrok_can_sees_a_dominant_ack_slot(tmp_path, name):
    wire, ai = custom(0x42A, b"\xde\xad") if name == "base" else custom(0x1AB, b"\x12", ext_id=0x2CDEF)
    b = run([wire])
    vcd = tmp_path / "can.vcd"
    write_vcd(vcd, b.rec, ["bus"], real=True, start=1500)
    out = sigrok(vcd, "can:can_rx=bus:nominal_bitrate=500000", "can=ack-slot:ack-delimiter:crc-delimiter:warnings")
    txt = [t.lower() for _, t in out]
    assert any("ack" in t for t in txt), txt
    assert not [t for t in txt if "error" in t or "warn" in t or "recessive" in t], txt


# ---- planted faults: the oracle must flag each ----------------------------------------------------------------
def verdicts(b, idx):
    """Per frame: 'ack' (one drive, timing inside the ACK slot window), 'none', or 'bad' (anything else)."""
    out = []
    drives = node_drives(b)
    for k, ai in enumerate(idx):
        s, e = ack_window(b, k, ai)
        mine = [d for d in drives if s - BIT <= d[0] <= e + BIT]
        if not mine:
            out.append("none")
            continue
        try:
            check_acked(b, k, ai)
            out.append("ack" if len(mine) == 1 else "bad")
        except AssertionError:
            out.append("bad")
    return out


def battery(source):
    stuffed = custom(stuff_after_crc(1))
    frames = [custom(0x123, b"\xde\xad"), custom(0x1AB, b"\x12\x34", ext_id=0x2CDEF), custom(0x2F1, rtr=1, dlc=5),
              custom(0x321, b"\x01\x02", crc_xor=0x0010), stuffed, custom(0x7FF, b"\xff" * 8, dlc=12)]
    wires, idx = zip(*frames)
    return verdicts(run(list(wires), source=source), idx)


def drift(source):
    b = run([WORST[3][0]], ppm=20000, source=source)
    return verdicts(b, [WORST[3][1]])


GOOD = ["ack", "ack", "ack", "none", "ack", "ack"]
FAULTS = {
    "ACK even with a wrong CRC": ("    jmp !crc_ok idle                ; wrong CRC: no ACK\n", "    nop\n", battery),
    "never drives the ACK": ("    set pins, 0 [31]                ; dominant", "    set pins, 1 [31]                ; dominant", battery),
    "ACK one bit early": ("    nop [31]                        ; tick 9 to 41\n    nop [14]                        ; to 56\n",
                          "    nop [31]\n", battery),
    "ACK one bit late": ("    nop [14]                        ; to 56\n", "    nop [14]\n    nop [31]\n    nop [7]\n", battery),
    "ACK held into the ACK delimiter": ("    nop [7]\n    set pins, 1", "    nop [31]\n    set pins, 1", battery),
    "stuff bit after the CRC ignored": ("    jmp !x late_ack                 ; X = 0: a stuff bit follows the last CRC bit\n",
                                        "    nop\n", battery),
    "extended frame read as base": ("    jmp ext\\@                       ; 11 extended frame", "    jmp base\\@", battery),
    "CRC not reset at SOF": ("    crc reset\n", "", battery),
    "remote frame has data bytes": ("    set y, 1                        ; remote frame: no data bytes", "    set y, 0", battery),
    "no hard resync on edges": ("    jmp s1_\\S [22]                  ; edge seen: next sample 24 ticks (60 %) after it",
                                "    jmp s1_\\S [10]", drift),
}


def test_good_firmware_passes_the_battery_and_the_drift_case():
    src = fw_source("can_ack_node.pasm")
    assert battery(src) == GOOD
    assert drift(src) == ["ack"]


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new, scenario = FAULTS[name]
    src = fw_source("can_ack_node.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)                                    # the planted fault must still be a valid program
    try:
        got = scenario(bad)
    except Exception:
        got = None                                   # a crash at run time counts as detected
    assert got != (GOOD if scenario is battery else ["ack"]), name
