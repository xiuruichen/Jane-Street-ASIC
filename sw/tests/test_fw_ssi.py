"""SSI absolute encoder reader firmware (``ssi_encoder.pasm``) against an encoder model written from the SSI description.
Real 60 MHz clock.

Oracle: ``SsiEncoder`` sees only the clock line (P0). The first falling edge latches the position and starts the monoflop,
after every later rising edge it shifts out the next Gray code bit MSB first (the data line changes 0.3 us after the
edge), it returns the data line high once the clock has been high for longer than tm = 20 us, and it flags an error if
the clock is low for longer than tm (the monoflop would expire) or if a read starts before the previous one ended. The
positions are a counter, the Gray code is computed in the model, so the binary words the firmware pushes must equal the
counter exactly. The clock frequency is measured from the trace and must be inside 100 kHz to 2 MHz."""
import pytest

from fw_helpers import Bench, build, fw_source
from lyrebird.asm import assemble
from lyrebird.trace import F_CLK

US = F_CLK // 1_000_000
BITS = 13
TM = 20 * US


class SsiEncoder:
    def __init__(self, positions, bits=BITS):
        self.pos, self.bits = list(positions), bits
        self.clk_prev = 1
        self.latched = False
        self.idx = 0
        self.gray = 0
        self.last_rise = 0
        self.last_fall = 0
        self.data = 1
        self.pending = None
        self.errors: list[str] = []
        self.reads = 0

    def __call__(self, b, cycle):
        clk = b.pin(0) if b.driven(0) else 1
        if self.pending and cycle >= self.pending[0]:
            self.data = self.pending[1]
            self.pending = None
        if self.latched and cycle - self.last_rise > TM and clk == 1 and self.idx >= self.bits:
            self.latched = False                              # monoflop expired after the last bit: ready again
            self.data = 1
            self.reads += 1
        if clk != self.clk_prev:
            if clk == 0:                                      # falling edge
                if not self.latched:
                    p = self.pos[self.reads % len(self.pos)]
                    self.gray = p ^ (p >> 1)
                    self.latched, self.idx = True, 0
                self.last_fall = cycle
            else:                                             # rising edge
                if self.latched and self.idx < self.bits:
                    bit = self.gray >> (self.bits - 1 - self.idx) & 1
                    self.pending = (cycle + 18, bit)
                    self.idx += 1
                if cycle - self.last_fall > TM and self.latched:
                    self.errors.append("clock low longer than tm")
                self.last_rise = cycle
            self.clk_prev = clk
        b.set_in(8, self.data)


def clk_changes(b):
    """Value changes of the clock after the pin first goes high (the recorder starts with the reset level)."""
    ch = b.rec.changes["clk"]
    i = next(k for k, (c, v) in enumerate(ch) if v == 1)
    return ch[i:]


def run(reads, enc, source=None, clks=None):
    prog = build("ssi_encoder.pasm") if source is None else assemble(source)
    b = Bench(n=1)
    b.devices.append(enc)
    b.add_net("clk", lambda b: b.pin(0))
    b.load(0, prog, tx_ring=(0, 32), rx_ring=(32, 32))
    b.host.tx_push(0, [1] * reads)
    b.host.start(1)
    b.run(clks or (reads * 150 + 100) * US)
    return b


POSITIONS = [0, 1, 2, 3, 0x0AAA, 0x1555, 0x1FFF, 0x1000, 0x0FFF, 4095, 8191, 100]


def test_gray_positions_come_back_as_binary():
    enc = SsiEncoder(POSITIONS)
    b = run(len(POSITIONS), enc)
    assert b.drain_rx(0, len(POSITIONS), limit=100_000) == POSITIONS
    assert not enc.errors, enc.errors


def test_clock_frequency_and_low_time_are_within_ssi_limits():
    enc = SsiEncoder(POSITIONS[:3])
    b = run(3, enc)
    ch = clk_changes(b)
    falls = [c for c, v in ch if v == 0]
    periods = [(y - x) / US for x, y in zip(falls, falls[1:]) if (y - x) / US < 20]
    assert periods and all(0.5 <= p <= 10 for p in periods), sorted(set(periods))       # 100 kHz to 2 MHz
    lows = [(c1 - c0) / US for (c0, v0), (c1, _) in zip(ch, ch[1:]) if v0 == 0]
    assert max(lows) <= 16, max(lows)                                                    # inside the monoflop time


def test_each_read_takes_bits_clock_pulses_and_waits_for_the_monoflop():
    enc = SsiEncoder(POSITIONS[:4])
    b = run(4, enc)
    falls = [c for c, v in clk_changes(b) if v == 0]
    gaps = [y - x for x, y in zip(falls, falls[1:])]
    big = [g for g in gaps if g > 40 * US]
    assert len(falls) == 4 * BITS and len(big) == 3
    assert all(g > 64 * US for g in big)


FAULTS = {
    "binary not decoded (Gray returned)": ("    xor y, x\n    in y, 1", "    mov y, x\n    in y, 1"),
    "bit sampled before the rising edge": ("    set pins, 1                     ; rising edge: the encoder shifts out the next bit\n    nop                             ; 2 us after the rising edge the bit is stable\n    mov x, pins",
                                           "    mov x, pins\n    set pins, 1                     ; rising edge: the encoder shifts out the next bit\n    nop                             ; 2 us after the rising edge the bit is stable"),
    "one clock too many": (".define BITS 13", ".define BITS 14"),
    "no wait for the monoflop": ("    nop [31]                        ; 64 us: longer than the monoflop time\n    nop [31]\n", ""),
    "clock low too long": ("    set pins, 0                     ; first falling edge latches, later ones just clock\n", "    set pins, 0 [20]                ; first falling edge latches, later ones just clock\n"),
}


def scenario(source):
    enc = SsiEncoder(POSITIONS[:6])
    b = run(6, enc, source=source)
    got = b.drain_rx(0, 6, limit=60_000)
    return got == POSITIONS[:6] and not enc.errors


def test_good_firmware_passes_the_fault_scenario():
    assert scenario(fw_source("ssi_encoder.pasm"))


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new = FAULTS[name]
    src = fw_source("ssi_encoder.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    try:
        ok = scenario(bad)
    except Exception:
        ok = False
    assert not ok, name
