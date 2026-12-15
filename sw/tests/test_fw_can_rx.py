"""CAN receiver firmware (listen-only monitor) at the real 60 MHz clock, 500 kbit/s.

Stimulus: frames built here (stuffing, CRC-15 by polynomial division) and driven on RXD with 120-clk
bits. Oracles: sigrok ``can`` decodes the same bus trace; an independent destuffer / CRC-15 checker in
this file parses what the firmware captured. Planted faults must be flagged."""
import pytest

from fw_helpers import Bench, build, stim_device
from polyglot.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
BIT = 120


# ---- independent CAN frame builder and checker ------------------------------------------------
def crc15(bits):
    reg = 0
    for b in bits:
        nxt = b ^ (reg >> 14 & 1)
        reg = (reg << 1) & 0x7FFF
        if nxt:
            reg ^= 0x4599
    return reg


def bits_of(v, n):
    return [(v >> (n - 1 - i)) & 1 for i in range(n)]


def stuff(bits):
    out, run, prev = [], 0, None
    for b in bits:
        out.append(b)
        run = run + 1 if b == prev else 1
        prev = b
        if run == 5:
            out.append(1 - b)
            prev, run = 1 - b, 1
    return out


def frame_bits(ident, data=b"", rtr=0, ext_id=None, ack=True, crc_xor=0, break_stuff=False):
    """Unstuffed body, stuffed wire bits and the trailer (CRC del, ACK, ACK del, EOF, IFS)."""
    if ext_id is None:
        body = [0] + bits_of(ident, 11) + [rtr, 0, 0] + bits_of(len(data), 4)
    else:
        body = ([0] + bits_of(ident, 11) + [1, 1] + bits_of(ext_id, 18) + [rtr, 0, 0]
                + bits_of(len(data), 4))
    for byte in data:
        body += bits_of(byte, 8)
    body += bits_of(crc15(body) ^ crc_xor, 15)
    wire = stuff(body)
    if break_stuff:                          # replace the first stuff bit by the repeated level
        for i in range(1, len(wire)):
            if wire[i] != wire[i - 1] and wire[i - 5:i] == [wire[i - 1]] * 5:
                wire[i] = wire[i - 1]
                break
    return body, wire + [1, 0 if ack else 1, 1] + [1] * 7 + [1] * 3


def check_capture(raw):
    """Destuff a captured raw bit list, verify stuff rule and CRC-15, return the fields."""
    body, run, prev = [], 0, None
    i = 0
    need = None
    while i < len(raw):
        b = raw[i]
        if run == 5:
            if b == prev:
                return {"error": "stuff"}
            prev, run = b, 1
            i += 1
            continue
        body.append(b)
        run = run + 1 if b == prev else 1
        prev = b
        i += 1
        if len(body) >= 19 and need is None:
            ide = body[13]
            if ide:
                if len(body) < 39:
                    continue
                dlc = int("".join(map(str, body[35:39])), 2)
                hdr = 39
            else:
                dlc = int("".join(map(str, body[15:19])), 2)
                hdr = 19
            need = hdr + 8 * min(dlc, 8) + 15
            info = (hdr, dlc)
        if need is not None and len(body) == need:
            break
    if need is None or len(body) != need:
        return {"error": "short"}
    if crc15(body[:-15]) != int("".join(map(str, body[-15:])), 2):
        return {"error": "crc"}
    hdr, dlc = info
    data = bytes(int("".join(map(str, body[hdr + 8 * k: hdr + 8 * k + 8])), 2) for k in range(min(dlc, 8)))
    return {"id": int("".join(map(str, body[1:12])), 2), "dlc": dlc, "data": data,
            "rtr": body[12] if hdr == 19 else body[32], "ext": hdr == 39,
            "crc": int("".join(map(str, body[-15:])), 2)}


# ---- bench ---------------------------------------------------------------------------------
def bus_events(frames, start, ppm=0, gap_bits=12):
    ev, t = [(0, 1)], float(start)
    bit = BIT * (1 + ppm * 1e-6)
    for bits in frames:
        for b in bits:
            ev.append((round(t), b))
            t += bit
        t += gap_bits * bit
    return ev, round(t)


def run_rx(frames, ppm=0):
    b = Bench()
    b.ext_ui = 1
    b.add_net("can", lambda b: b.ext_ui & 1)
    b.load(0, build("can_rx.pasm"), rx_ring=(0, 64))
    b.host.start(1)
    ev, end = bus_events(frames, b.host.cycle + 2000, ppm)
    b.devices.append(stim_device(ev, 8))
    b.run(end - b.host.cycle + 2000)
    return b


def capture_frames(b, frames):
    """Pop exactly the words the frames produce and split them into raw bit lists."""
    out = []
    for wire in frames:
        n = wire_capture_len(wire)
        words = b.drain_rx(0, n // 32 + 2, limit=20000)
        full, part, cnt = words[:-2], words[-2], words[-1]
        assert cnt == n, (cnt, n)
        bits = [x for w in full for x in bits_of(w, 32)] + (bits_of(part, cnt % 32) if cnt % 32 else [])
        out.append(bits)
    return out


def wire_capture_len(wire):
    """Sampled bits: SOF up to and including the sixth recessive bit in a row after the CRC."""
    run = 0
    for i, bit in enumerate(wire):
        run = run + 1 if bit else 0
        if run == 6:
            return i + 1
    raise AssertionError("no 6 recessive bits")


CASES = [
    (0x123, b""),
    (0x7FF, b"\xff" * 8),
    (0x000, b"\x00" * 8),
    (0x42A, b"\xde\xad\xbe\xef"),
    (0x555, b"\x55\xaa\x01"),
]


@pytest.mark.parametrize("ident,data", CASES)
def test_can_rx_captures_and_decodes_frames(ident, data):
    body, wire = frame_bits(ident, data)
    b = run_rx([wire, wire])
    for raw in capture_frames(b, [wire, wire]):
        n = wire_capture_len(wire)
        assert raw == wire[:n], "captured bits differ from the bus"
        r = check_capture(raw)
        assert (r["id"], r["data"], r["dlc"]) == (ident, data, len(data)), r


def test_can_rx_extended_frame_and_unacked_frame():
    body, wire = frame_bits(0x1AB, b"\x12\x34", ext_id=0x2CDEF, ack=False)
    b = run_rx([wire])
    raw, = capture_frames(b, [wire])
    r = check_capture(raw)
    assert r["ext"] and r["id"] == 0x1AB and r["data"] == b"\x12\x34", r


def test_can_rx_back_to_back_frames_after_minimum_gap():
    frames = [frame_bits(0x100 + i, bytes([i]) * (i % 4))[1] for i in range(4)]
    b = run_rx(frames)
    for i, raw in enumerate(capture_frames(b, frames)):
        r = check_capture(raw)
        assert r["id"] == 0x100 + i and r["data"] == bytes([i]) * (i % 4)


WORST_FRAMES = [
    (0x000, b"\x00" * 8),                                  # long dominant runs and stuff bits
    (0x7FF, b"\xff" * 8),                                  # long recessive runs
    (0x3A5, b"\x0f\xf0\x33\xcc\x5a\xa5\x69\x96"),
    (0x1F0, b"\xf8\x07\xf8\x07\xc3\x3c\x80\x7f"),          # runs of five either side of edges
]


@pytest.mark.parametrize("pct", [-2.5, -1.5, -0.5, 0.5, 1.5, 2.5])
def test_can_rx_bit_clock_tolerance_sweep(pct):
    """Firmware resync on every recessive-to-dominant edge: +-2.5 % bit-clock error over worst-case stuffed frames
    (the CAN 2.0 oscillator budget is +-1.58 %; the old SOF-only sync tolerated about +-0.3 %)."""
    wires = [frame_bits(i, d)[1] for i, d in WORST_FRAMES]
    b = run_rx(wires, ppm=int(pct * 10000))
    for wire, raw in zip(wires, capture_frames(b, wires)):
        assert raw == wire[:wire_capture_len(wire)], pct


# ---- planted faults: the oracle must flag them ------------------------------------------------
def test_planted_wrong_crc_is_flagged():
    body, wire = frame_bits(0x321, b"\x01\x02", crc_xor=0x0010)
    b = run_rx([wire])
    raw, = capture_frames(b, [wire])
    assert check_capture(raw) == {"error": "crc"}


def test_planted_flipped_data_bit_is_flagged():
    body, wire = frame_bits(0x321, b"\x01\x02")
    for k in range(25, 40):                        # a flip that the destuffer sees as a CRC error
        bad = list(wire)
        bad[k] ^= 1
        n = wire_capture_len(bad)
        if check_capture(bad[:n]).get("error") == "crc":
            break
    else:
        raise AssertionError("no suitable bit")
    b = run_rx([bad])
    raw, = capture_frames(b, [bad])
    assert raw == bad[:n] and check_capture(raw) == {"error": "crc"}


def test_planted_stuff_violation_is_flagged():
    body, wire = frame_bits(0x000, b"\x00")
    bad = list(wire)
    i = next(k for k in range(1, len(bad)) if bad[k] != bad[k - 1] and bad[k - 5:k] == [bad[k - 1]] * 5)
    bad[i] = bad[i - 1]                           # six equal bits where a stuff bit belongs
    b = run_rx([bad])
    raw, = capture_frames(b, [bad])
    assert check_capture(raw) == {"error": "stuff"}


@needs_sigrok
@pytest.mark.parametrize("ident,data", [(0x42A, b"\xde\xad\xbe\xef"), (0x7FF, b"")])
def test_can_rx_agrees_with_sigrok_can_decoder(tmp_path, ident, data):
    from polyglot.trace import sigrok, write_vcd
    body, wire = frame_bits(ident, data)
    b = run_rx([wire])
    raw, = capture_frames(b, [wire])
    mine = check_capture(raw)
    vcd = tmp_path / "can.vcd"
    write_vcd(vcd, b.rec, ["can"], real=True, start=1500)
    out = sigrok(vcd, "can:can_rx=can:nominal_bitrate=500000",
                 "can=id:full-id:data:dlc:crc-sequence")
    txt = [t for _, t in out]
    assert any(f"0x{ident:x}" in t.lower() or f"{ident:03x}" in t.lower() for t in txt), txt[:6]
    for byte in data:
        assert any(f"{byte:02x}" in t.lower() for t in txt)
    assert any(f"{mine['crc']:x}" in t.lower() or str(mine["crc"]) in t for t in txt), (mine["crc"], txt)


# ---- reference: what the hardware RESYNC path gives (inline program, not a counted firmware) ---------------
HW_RESYNC_SRC = """
.config {
    in_base=8
    in_shift_right=0
    autopush=1 push_thresh=32
    baud=500000 ticks_per_bit=1 fclk=60000000
    resync=1
}
    cfg coder_rx mode=nrz idle en
.wrap_target
    in pins, 1
.wrap
"""


@pytest.mark.parametrize("pct", [-8.0, -5.0, 5.0, 8.0])
def test_reference_hardware_resync_raw_sampler_tolerates_8_percent(pct):
    """CFG RESYNC (re-aligns the divider on every edge) with one tick per bit and a one-instruction sampling loop:
    the raw stuffed stream of a frame survives +-8 % bit-clock error (measured). It cannot find the end of a frame or
    skip idle: the tick budget is one instruction per bit, so every idle bit also becomes a pushed bit (the reason
    can_rx.pasm does the resync in firmware instead)."""
    from polyglot.asm import assemble
    prog = assemble(HW_RESYNC_SRC)
    for ident, data in WORST_FRAMES[:2]:
        wire = frame_bits(ident, data)[1]
        b = Bench()
        b.ext_ui = 1
        b.load(0, prog, rx_ring=(0, 64))
        b.host.start(1)
        ev, end = bus_events([wire], b.host.cycle + 2000, int(pct * 10000))
        b.devices.append(stim_device(ev, 8))
        b.run(end - b.host.cycle + 2000)
        words = b.drain_rx(0, 40, limit=3000)
        stream = "".join(format(w, "032b") for w in words)
        want = "".join(map(str, wire[:wire_capture_len(wire)]))
        assert want in stream, (pct, ident)
