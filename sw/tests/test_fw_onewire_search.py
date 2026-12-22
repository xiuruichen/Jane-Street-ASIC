"""1-Wire ROM search firmware (``onewire_search.pasm``) against a Python 1-Wire network.

Oracle: ``SearchNet`` is a bus with several devices on one wired-AND line. Every device has its own ROM and runs the
SEARCH ROM / ALARM SEARCH state machine of Maxim AN187 as a device sees it: it answers the bit and then its complement
in two read slots, reads the master's direction in a write slot and drops out when it disagrees. It sees only the
line (falling edges, release times), never the firmware. The host side of the search (the binary-tree walk, AN187
LastZero) is written in this file and decodes the words the firmware returns. A search is correct when it finds
exactly the ROMs of the devices on the bus, each once, in tree order, and the line carries the slot timing of the
Maxim standard-speed tables (read low 1 to 15 us, write 1 low 1 to 15 us, write 0 low 60 to 120 us, reset at least 480 us).
The sigrok ``onewire_network`` decoder reads the same trace as a second opinion.
"""
import pytest

from fw_helpers import Bench, build, fw_source
from lyrebird.asm import assemble
from lyrebird.trace import F_CLK, have_sigrok, sigrok, write_vcd

US = F_CLK // 1_000_000
SEARCH, ALARM = 0xF0, 0xEC
PASS_CLKS = (960 + 8 * 70 + 64 * 210 + 300) * US            # reset, command, 64 positions of three slots
needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")


class SearchNet:
    """Wired-AND 1-Wire line (DQ = P0) with several devices. ``roms`` are 64-bit integers, LSB first on the wire.
    ``alarm`` is the set of ROMs that answer ALARM SEARCH. A device holds the line low for ``hold_us`` after the
    falling edge of a read slot (the minimum a real device guarantees is 15 us)."""

    def __init__(self, roms, alarm=(), hold_us=15, pin=0):
        self.roms, self.alarm, self.hold_us, self.pin = list(roms), set(alarm), hold_us, pin
        self.mode, self.m_prev, self.t_fall = "idle", 0, 0
        self.pull_until = 0
        self.presence_at = None
        self.sample_at = None
        self.cmdbits: list[int] = []
        self.active: set[int] = set()
        self.pos = self.phase = 0
        self.bus = 1
        self.commands: list[int] = []
        self.resets = 0
        self.dir_fall = None
        self.dirs: list[int] = []                        # direction bit the master wrote, per position (all passes)

    def rom_bit(self, rom, i):
        return rom >> i & 1

    def __call__(self, b, cycle):
        us = US
        m = int(b.driven(self.pin) and not b.pin(self.pin))
        if self.presence_at is not None and cycle >= self.presence_at:
            self.pull_until, self.presence_at = cycle + 120 * us, None
        fall = m and not self.m_prev
        rise = self.m_prev and not m
        if fall:
            self.t_fall = cycle
            if self.mode == "cmd":
                self.sample_at = cycle + 30 * us
            elif self.mode == "search":
                if self.phase in (0, 1):
                    want = self.phase                       # a 0 bit pulls in slot 0, a 1 bit pulls in slot 1
                    if any(self.rom_bit(r, self.pos) == want for r in self.active):
                        self.pull_until = cycle + self.hold_us * us
                    self.phase += 1
                else:
                    self.sample_at = cycle + 30 * us
        elif rise and cycle - self.t_fall >= 400 * us:      # a reset pulse
            if self.mode == "search" and self.dir_fall == self.t_fall:
                self.dirs.pop()                             # the 30 us sample fell inside this reset, not a write slot
            self.mode, self.cmdbits = "cmd", []
            self.presence_at = cycle + 30 * us if self.roms else None
            self.resets += 1
        if self.sample_at is not None and cycle >= self.sample_at:
            val = 0 if m else 1
            self.sample_at = None
            if self.mode == "cmd":
                self.cmdbits.append(val)
                if len(self.cmdbits) == 8:
                    byte = sum(v << i for i, v in enumerate(self.cmdbits))
                    self.commands.append(byte)
                    if byte in (SEARCH, ALARM):
                        self.mode, self.pos, self.phase = "search", 0, 0
                        self.active = set(self.roms if byte == SEARCH else self.alarm & set(self.roms))
                    else:
                        self.mode = "idle"
            elif self.mode == "search":
                self.dirs.append(val)
                self.dir_fall = self.t_fall
                self.active = {r for r in self.active if self.rom_bit(r, self.pos) == val}
                self.pos += 1
                self.phase = 0
                if self.pos == 64:
                    self.mode = "idle"
        self.m_prev = m
        self.bus = 0 if (m or cycle < self.pull_until) else 1
        b.set_in(self.pin, self.bus)


def decode_pass(words, path):
    """Host side of one pass: (status, [(bit, cmp)], directions or None). Position i is in bits 2*(i%16)+1:2*(i%16)
    of word i//16."""
    assert len(words) == 5, words
    status = words[4]
    pairs = [(words[i // 16] >> 2 * (i % 16) & 1, words[i // 16] >> (2 * (i % 16) + 1) & 1) for i in range(64)]
    dirs, disc = [], []
    for i, (bit, cmp_) in enumerate(pairs):
        if (bit, cmp_) == (1, 1):
            break
        if bit == cmp_:
            disc.append(i)
            dirs.append(path >> i & 1)
        else:
            dirs.append(bit)
    return status, pairs, dirs, disc


def next_path(dirs, disc):
    """AN187: the next pass takes the 1 branch at the last discrepancy where this pass took the 0 branch."""
    zeros = [i for i in disc if dirs[i] == 0]
    if not zeros:
        return None
    lz = zeros[-1]
    return sum(dirs[i] << i for i in range(lz)) | 1 << lz


def make_bench(net, source=None):
    prog = build("onewire_search.pasm") if source is None else assemble(source)
    b = Bench()
    b.devices.append(net)
    b.add_net("dq", lambda b: net.bus)
    b.add_net("master", lambda b: 0 if (b.driven(0) and not b.pin(0)) else 1)
    b.load(0, prog, tx_ring=(0, 32), rx_ring=(32, 32))
    b.host.start(1)
    b.net, b.prog = net, prog
    return b


def one_pass(b, command, path):
    b.host.tx_push(0, [command, path & 0xFFFFFFFF, path >> 32])
    words = b.drain_rx(0, 5, limit=PASS_CLKS * 2)
    assert not b.chip.wr_err
    return words


def enumerate_roms(b, command=SEARCH, max_passes=12):
    """Run AN187 on top of the firmware passes. Returns (ROMs found, number of passes)."""
    found, path, passes = [], 0, 0
    while path is not None and passes < max_passes:
        seen = len(b.net.dirs)
        words = one_pass(b, command, path)
        passes += 1
        status, pairs, dirs, disc = decode_pass(words, path)
        if status != 0:
            return found, passes, status
        # the host's reading of the words must agree with what the devices saw the master write on the line
        assert b.net.dirs[seen:] == dirs, (b.net.dirs[seen:], dirs)
        found.append(sum(d << i for i, d in enumerate(dirs)))
        path = next_path(dirs, disc)
    return found, passes, 0


def tree_order(roms):
    return sorted(roms, key=lambda r: [r >> i & 1 for i in range(64)])


def lows(rec, net):
    ch = rec.changes[net]
    return [(c0, c1) for (c0, v0), (c1, v1) in zip(ch, ch[1:]) if v0 == 0 and v1 == 1]


ROMS3 = [0x4A00_0000_00DD_AA28, 0x4A00_0000_00DD_AB28, 0x7B00_0000_0011_2210]        # two share their low byte and differ at bit 8, the third differs at bit 3
ROMS_TIGHT = [0x1234_5678_9ABC_DEF0, 0x1234_5678_9ABC_DEF1 << 0]                      # differ only in position 0
ROMS_LAST = [0x0123_4567_89AB_CDEF, 0x8123_4567_89AB_CDEF]                            # differ only in the last position


def check_timing(b, passes_start=0):
    """Line timing of every slot of the trace, against the Maxim standard-speed limits."""
    pulses = lows(b.rec, "master")
    assert pulses
    reset = pulses[0]
    assert (reset[1] - reset[0]) / US >= 480
    slots = pulses[1:]
    assert len(slots) >= 8 + 3 * 64
    for k, (f, r) in enumerate(slots[:8]):
        bit = SEARCH >> k & 1
        d = (r - f) / US
        assert (1 <= d <= 15) if bit else (60 <= d <= 120), ("command bit", k, d)
    for k, (f, r) in enumerate(slots[8:8 + 192]):
        d = (r - f) / US
        assert 1 <= d <= 15 or 60 <= d <= 120, ("search slot", k, d)
    gaps = [(slots[i + 1][0] - slots[i][0]) / US for i in range(len(slots) - 1) if i < 8 + 191]
    assert min(gaps) >= 60, min(gaps)                         # slot length (falling edge to falling edge)


def test_three_devices_found_once_each_in_tree_order():
    net = SearchNet(ROMS3)
    b = make_bench(net)
    found, passes, status = enumerate_roms(b)
    assert status == 0
    assert found == tree_order(ROMS3), [hex(r) for r in found]
    assert passes == 3 and net.commands == [SEARCH] * 3 and net.resets == 3
    check_timing(b)


def test_single_device_one_pass():
    net = SearchNet([0x0000_00AB_CDEF_1128])
    b = make_bench(net)
    found, passes, status = enumerate_roms(b)
    assert (found, passes, status) == ([0x0000_00AB_CDEF_1128], 1, 0)


@pytest.mark.parametrize("roms", [ROMS_TIGHT, ROMS_LAST], ids=["differ_at_first_bit", "differ_at_last_bit"])
def test_devices_that_differ_only_at_one_end(roms):
    net = SearchNet(roms)
    b = make_bench(net)
    found, passes, status = enumerate_roms(b)
    assert found == tree_order(roms) and passes == 2 and status == 0


def test_alarm_search_finds_only_the_alarmed_devices():
    alarm = [ROMS3[0], ROMS3[2]]
    net = SearchNet(ROMS3, alarm=alarm)
    b = make_bench(net)
    found, passes, status = enumerate_roms(b, ALARM)
    assert found == tree_order(alarm) and passes == 2 and status == 0
    assert net.commands == [ALARM, ALARM]


def test_no_device_reports_no_presence_and_keeps_the_ring_aligned():
    net = SearchNet([])
    b = make_bench(net)
    words = one_pass(b, SEARCH, 0xFFFF_FFFF_FFFF_FFFF)
    assert words == [0, 0, 0, 0, 1]
    # the next command must not read a leftover path word as its command byte
    net.roms = [0x55]
    net.pull_until = 0
    found, passes, status = enumerate_roms(b)
    assert (found, passes, status) == ([0x55], 1, 0)


def test_no_alarmed_device_reports_status_2_and_pads_the_block():
    net = SearchNet(ROMS3, alarm=[])
    b = make_bench(net)
    words = one_pass(b, ALARM, 0xFFFF_FFFF_FFFF_FFFF)
    assert words[1:4] == [0, 0, 0] and words[4] == 2 and words[0] == 0b11, words
    found, passes, status = enumerate_roms(b)                       # a following full search still works
    assert found == tree_order(ROMS3) and status == 0


@needs_sigrok
def test_sigrok_network_layer_sees_a_search_rom_command(tmp_path):
    net = SearchNet(ROMS3[:2])
    b = make_bench(net)
    one_pass(b, SEARCH, 0)
    vcd = tmp_path / "ow.vcd"
    start = next(c for c, v in b.rec.changes["dq"] if v == 0) - 600
    write_vcd(vcd, b.rec, ["dq"], real=True, start=start)
    out = sigrok(vcd, "onewire_link:owr=dq,onewire_network", "onewire_network=text", downsample=10)
    texts = " | ".join(t for _, t in out)
    assert "Search ROM" in texts or "SEARCH ROM" in texts.upper(), texts[:400]


# ---- planted faults -------------------------------------------------------------------------------------------------

def two_device_search(source):
    net = SearchNet(ROMS3[:2])
    b = make_bench(net, source)
    found, passes, status = enumerate_roms(b, max_passes=3)
    if status != 0 or found != tree_order(ROMS3[:2]):
        return False
    try:
        check_timing(b)
    except AssertionError:
        return False
    return True


FAULTS = {
    "discrepancy ignores the path": ("    jmp !y dir0\n    jmp dir1", "    jmp dir0\n    jmp dir1", None),
    "1 and 0 writes a 0": ("    jmp dir1                        ; 1 and 0", "    jmp dir0                        ; 1 and 0", None),
    "path bit never shifted out": ("    out y, 1                        ; path bit of this position",
                                   "    out null, 1                     ; path bit of this position", None),
    "late sample": ("    set pindirs, 0\n    delay_us 4\n    in pins, 1", "    set pindirs, 0\n    delay_us 14\n    in pins, 1", None),
    "reset pulse too short": ("    delay_us 490", "    delay_us 300", None),
    "one position short": ("    set x, 63                       ; 64 positions", "    set x, 62                       ; 64 positions", None),
}


def test_good_firmware_passes_the_fault_scenario():
    assert two_device_search(fw_source("onewire_search.pasm"))


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new, _ = FAULTS[name]
    src = fw_source("onewire_search.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    try:
        ok = two_device_search(bad)
    except Exception:
        ok = False
    assert not ok, name
