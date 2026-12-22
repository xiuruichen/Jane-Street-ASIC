"""HD44780 busy-flag driver (``hd44780_busy.pasm``) against an HD44780 bus model written from the datasheet.

Oracle (independent of the firmware): ``HD44780Bus`` sees only the pins (E P4, RS P5, R/W P6, D4..D7 P0..P3) and
drives D4..D7 only while R/W = 1 and E = 1. Rules taken from the HD44780U datasheet: 4-bit transfers are two nibbles,
high first; the busy flag is DB7 and is read as the first nibble of a read, with the address counter (AC) in the
second nibble (Interfacing to the MPU, Figure 18); the chip ignores writes while BF = 1; clear and home take 1.52 ms
(Table 6, at fosc 270 kHz) and other instructions 37 us; read data is valid tDDR after E rises. Bus timing is checked
against both rows of the HD44780U table (VCC 4.5-5.5 V and 2.7-4.5 V): the model uses the larger minimums
(tcycE 1000 ns, PWEH 450 ns, tAS 60 ns, tDSW 195 ns) and the larger tDDR max (360 ns). tH = 10 ns is checked as given.
The "fast" busy time is a test assumption, not a datasheet value.

Initialisation: "Initializing by Instruction" (wait more than 15 ms, 0x3, wait more than 4.1 ms, 0x3, wait more than
100 us, 0x3, 0x2). The model treats the three 8-bit 0x3 writes and the 0x2 switch as init operations.

Speed: each distinct case is simulated once (``run`` caches by case) and stops as soon as the checked events have
happened, so the 25 ms of datasheet init is paid once per distinct firmware or bus case.
"""
import pytest

from fw_helpers import Bench, build, fw_source
from fw_models import sigrok_run
from lyrebird.asm import assemble
from lyrebird.trace import F_CLK, have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")

US = F_CLK // 1_000_000             # clocks per microsecond
MS = 1000 * US


def clk_ns(ns: int) -> int:
    """Clocks covering ``ns`` nanoseconds (rounded up)."""
    return -(-ns * F_CLK // 1_000_000_000)


TDDR = clk_ns(360)                  # read data valid, max (VCC 2.7-4.5 V row)
TAS = clk_ns(60)                    # address/data setup before E rises (VCC 2.7-4.5 V row)
TDSW = clk_ns(195)                  # data setup before E falls (VCC 2.7-4.5 V row)
TH = clk_ns(10)                     # data hold after E falls (both rows)
PWEH_MIN = clk_ns(450)              # E high, min (VCC 2.7-4.5 V row)
TCYC_MIN = clk_ns(1000)             # E cycle, min (VCC 2.7-4.5 V row)
CLEAR_BUSY_SLOW = 1520 * US         # Table 6: clear / home, 1.52 ms at fosc 270 kHz
OTHER_BUSY = 37 * US                # Table 6: other instructions, 37 us
CLEAR_BUSY_FAST = 400 * US          # test assumption
INIT_CMDS = [(0, 0x28), (0, 0x08), (0, 0x01), (0, 0x06), (0, 0x0C)]
POLL_LIMIT = 2 * MS + 500 * US      # firmware BF poll limit (2 ms) plus margin
GOOD = [(1, ord("H")), (1, ord("i")), (0, 0xC0), (1, ord("!")), (0, 0x01)]


class HD44780Bus:
    """HD44780 in 4-bit mode on D4..D7 (P0..P3), E (P4), RS (P5), R/W (P6)."""

    def __init__(self, clear_busy=CLEAR_BUSY_SLOW, other_busy=OTHER_BUSY, stuck=False):
        self.clear_busy = clear_busy
        self.other_busy = other_busy
        self.stuck = stuck                    # BF stays 1 once the init commands are done
        self.busy_until = 0
        self.last = 0
        self.violations: list[str] = []
        self.executed: list[tuple[int, int]] = []
        self.bf_reads: list[int] = []
        self.stage8 = True                    # 8-bit init until the 0x2 switch
        self.nib = 0                          # 0 expects a first nibble, 1 a second
        self.pending = None                   # 'w' or 'r': kind of the open nibble pair
        self.hi = 0
        self.read_val = 0
        self.e = 0
        self.rise = None
        self.prev_rise = None
        self.last_fall = -10**9
        self.last_change = -10**9
        self.sig = None
        self.last_ctl = None

    def busy(self, cycle: int) -> bool:
        return cycle < self.busy_until or (self.stuck and len(self.executed) >= len(INIT_CMDS))

    def __call__(self, b: Bench, cycle: int) -> None:
        self.last = cycle
        e, rs, rw = b.pin(4), b.pin(5), b.pin(6)
        d_drv = all(b.driven(i) for i in range(4))
        d_val = sum(b.pin(i) << i for i in range(4)) if d_drv else None
        # the chip drives D4..D7 only during a read with E high, valid TDDR after E rises
        for i in range(4):
            if e and rw and not b.driven(i):
                garbage = self.rise is None or cycle - self.rise < TDDR
                bit = (self.read_val >> i) & 1
                b.set_in(i, 1 - bit if garbage else bit)
            else:
                b.set_in(i, 0)
        sig = (rs, rw, d_val)
        if sig != self.sig:
            if (rs, rw) != self.last_ctl and e:
                self.violations.append(f"cycle {cycle}: RS/RW changed while E high")
            if e == 0 and cycle - self.last_fall < TH:
                self.violations.append(f"cycle {cycle}: data changed within tH after E fall")
            if e and rw == 0 and d_val != (self.sig or (0, 0, 0))[2]:
                self.violations.append(f"cycle {cycle}: data changed while E high")
            self.sig = sig
            self.last_ctl = (rs, rw)
            self.last_change = cycle
        if e and not self.e:                  # E rising edge
            if self.prev_rise is not None and cycle - self.prev_rise < TCYC_MIN:
                self.violations.append(f"cycle {cycle}: tcycE below minimum")
            if cycle - self.last_change < TAS:
                self.violations.append(f"cycle {cycle}: RS/RW/data changed less than tAS before E rise")
            if rw and d_drv:
                self.violations.append(f"cycle {cycle}: bus contention on D4..D7 during a read")
            self.prev_rise = cycle
            self.rise = cycle
            if rw:
                bf = 1 if self.busy(cycle) else 0
                self.read_val = (bf << 3) if self.nib == 0 else 0
                if self.nib == 0:
                    self.bf_reads.append(bf)
        if not e and self.e:                  # E falling edge
            high = cycle - self.rise
            if high < PWEH_MIN:
                self.violations.append(f"cycle {cycle}: E high {high} clks, below PWEH minimum {PWEH_MIN}")
            if not rw and cycle - self.last_change < TDSW:
                self.violations.append(f"cycle {cycle}: data set less than tDSW before E fall")
            self.last_fall = cycle
            if not rw and d_val is None:
                self.violations.append(f"cycle {cycle}: write E pulse with D4..D7 not driven by the DUT")
                self.e = e
                return
            self._nibble(cycle, rs, rw, d_val)
        self.e = e

    def _nibble(self, cycle, rs, rw, d_val):
        if rw:                                # read: first nibble is BF/AC high, second is AC low
            if self.stage8:
                self.violations.append(f"cycle {cycle}: read before 4-bit mode")
            elif self.nib == 0:
                self.nib, self.pending = 1, "r"
            elif self.pending == "r":
                self.nib, self.pending = 0, None
            else:
                self.violations.append(f"cycle {cycle}: read nibble inside a write byte")
                self.nib, self.pending = 0, None
            return
        if self.stage8:                       # init: 0x3 (8-bit function set) x3, then 0x2 switches to 4-bit
            if d_val == 3:
                return
            if d_val == 2:
                self.stage8 = False
                return
            self.violations.append(f"cycle {cycle}: bad init nibble {d_val:#x}")
            return
        if self.nib == 0:
            self.nib, self.pending, self.hi = 1, "w", d_val
            return
        if self.pending == "r":
            self.violations.append(f"cycle {cycle}: write after a single BF nibble (second nibble missing)")
            self.nib, self.pending = 0, None
            return
        self.nib, self.pending = 0, None
        byte = self.hi << 4 | d_val
        if self.busy(cycle):
            self.violations.append(f"cycle {cycle}: write while busy (byte {byte:#04x})")
            return
        self.executed.append((rs, byte))
        if not rs and byte in (0x01, 0x02):
            self.busy_until = cycle + self.clear_busy
        else:
            self.busy_until = cycle + self.other_busy


def words_for(items):
    return [rs << 31 | byte << 23 for rs, byte in items]


_CACHE: dict = {}


def run(items, clear_busy=CLEAR_BUSY_SLOW, stuck=False, source=None):
    """Simulate one case and return ``{"b": bench, "bus": bus, "rx": words}``. Cached per case.

    Stops at the first point where every checked event has happened: all writes executed (GOOD), or the
    bounded poll has run out (stuck: the marker is due ``POLL_LIMIT`` after the last init command).
    """
    key = (tuple(items), clear_busy, stuck, source)
    if key in _CACHE:
        return _CACHE[key]
    prog = assemble(source) if source is not None else build("hd44780_busy.pasm")
    bus = HD44780Bus(clear_busy=clear_busy, stuck=stuck)
    b = Bench()
    b.devices.append(bus)
    b.add_net("e", lambda b: b.pin(4))
    b.add_net("rs", lambda b: b.pin(5))
    b.add_net("rw", lambda b: b.pin(6))
    for i in range(4):
        b.add_net(f"d{4 + i}", lambda b, i=i: b.pin(i))
    b.load(0, prog, tx_ring=(0, 32), rx_ring=(32, 32))
    b.host.tx_push(0, words_for(items))
    b.host.start(1)
    chunk = 50 * US
    if stuck:
        def done():
            return bool(bus.violations) or (len(bus.executed) >= len(INIT_CMDS) and bus.last >= bus.busy_until + POLL_LIMIT)
        limit = 60 * MS
    else:
        def done():
            return bool(bus.violations) or len(bus.executed) >= len(INIT_CMDS) + len(items)
        limit = 80 * MS
    while not done() and bus.last < limit:
        b.run(chunk)
    n_rx = 1 if stuck else len(items)
    rx = b.drain_rx(0, n_rx, limit=200_000)
    _CACHE[key] = {"b": b, "bus": bus, "rx": rx}
    return _CACHE[key]


def test_busy_poll_then_write_slow_clear():
    r = run(GOOD, clear_busy=CLEAR_BUSY_SLOW)
    bus = r["bus"]
    assert r["rx"] == [0] * len(GOOD)
    assert bus.executed == INIT_CMDS + [(rs, byte) for rs, byte in GOOD]
    assert bus.violations == []
    assert any(bus.bf_reads), "the busy flag was never seen high"


def test_busy_poll_then_write_fast_clear():
    r = run(GOOD, clear_busy=CLEAR_BUSY_FAST)
    bus = r["bus"]
    assert r["rx"] == [0] * len(GOOD)
    assert bus.executed == INIT_CMDS + [(rs, byte) for rs, byte in GOOD]
    assert bus.violations == []
    assert any(bus.bf_reads), "the busy flag was never seen high"


def test_stuck_busy_flag_times_out_and_drops_the_byte():
    r = run([(1, ord("A"))], stuck=True)
    assert r["rx"] == [0xFFFFFFFF]
    assert r["bus"].executed == INIT_CMDS
    assert r["bus"].violations == []


@needs_sigrok
def test_sigrok_parallel_sees_the_write_nibbles(tmp_path):
    r = run(GOOD)
    nets = ["d4", "d5", "d6", "d7", "rs", "e"]
    out = sigrok_run(tmp_path, r["b"], nets,
                     "parallel:clk=e:d0=d4:d1=d5:d2=d6:d3=d7:d4=rs:clock_edge=falling", "parallel",
                     downsample=10)
    vals = [int(t, 16) for d, t in out]
    # the decoder also sees the busy-flag reads (RW high); the write nibbles are a subsequence in order
    want = [0x3, 0x3, 0x3, 0x2, 0x2, 0x8, 0x0, 0x8, 0x0, 0x1, 0x0, 0x6, 0x0, 0xC]
    it = iter(vals)
    assert all(any(v == x for v in it) for x in want)


# Planted faults: source edits (old, new) in hd44780_busy.pasm
FAULTS = {
    "BF sampled before the data is valid": (
        "    nop side 1 [1]                  ; E rises (first nibble)\n    jmp pin bf_hi side 1",
        "    jmp pin bf_hi side 1 [1]                  ; E rises (first nibble)\n"),
    "BF ignored": (
        "    jmp pin bf_hi side 1            ; sample D7 = BF 500 ns after E rise",
        "    nop side 1                      ; BF ignored"),
    "single BF nibble, AC nibble skipped": (
        "    nop side 1 [1]                  ; second nibble (AC), dropped\n    nop side 1\n    nop side 0 [1]\n",
        ""),
    "E high 250 ns in the write": (
        "    out pins, 4 side 0              ; high nibble\n    nop side 1 [2]",
        "    out pins, 4 side 0              ; high nibble\n    nop side 1 [0]"),
}


def scenario(source):
    r = run(GOOD, source=source)
    return r["rx"] == [0] * len(GOOD) and r["bus"].violations == [] and r["bus"].executed == INIT_CMDS + GOOD


def test_good_firmware_passes_the_fault_scenario():
    assert scenario(None)


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new = FAULTS[name]
    src = fw_source("hd44780_busy.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    try:
        assemble(bad)
        ok = scenario(bad)
    except Exception:
        ok = False
    assert not ok, name
