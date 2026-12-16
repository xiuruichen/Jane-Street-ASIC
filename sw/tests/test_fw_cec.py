"""HDMI-CEC initiator. Oracles: sigrok ``cec`` on the bus trace, and a follower model (``CecFollower``) that measures
every low and total time against the CEC timing windows, decodes the bytes by the 1.05 ms sample rule and ACKs
(self-written from the CEC signalling description, labelled so)."""
import pytest

from fw_helpers import Bench, build, fw_source
from polyglot.asm import assemble
from polyglot.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
FCLK = 60_000_000
# (low_min, low_max, total_min, total_max) in ms, from the CEC timing tables
WIN = {"start": (3.5, 3.9, 4.3, 4.7), "zero": (1.3, 1.7, 2.05, 2.75), "one": (0.4, 0.8, 2.05, 2.75)}


class CecFollower:
    """Wired-AND CEC bus with a pull-up. ``scale`` = clks per ms of the run (60000 at the real clock).
    The initiator's own low times are classified (start, 1, 0) and checked against the windows; the bus
    fall-to-fall times are checked as totals; the 10th bit of a block is the ACK bit."""

    def __init__(self, scale, ack=True):
        self.ms, self.ack = scale, ack
        self.bus, self.fol_until = 1, -1
        self.m_fall = None            # start of the initiator's current low
        self.last_fall = None         # last bus falling edge
        self.kind = None              # kind of the bit whose fall was last seen
        self.bits, self.n, self.started = [], 0, False
        self.bytes, self.eoms = [], []
        self.violations, self.acks_given = [], 0
        self.master_lows = []

    def __call__(self, b, cycle):
        master_low = b.driven(0) and not b.pin(0)
        bus = 0 if (master_low or cycle < self.fol_until) else 1
        b.set_in(0, bus)
        if master_low and self.m_fall is None:
            self.m_fall = cycle
            if self.started and self.n == 9 and self.ack:           # the ACK bit begins: hold the line low for 1.5 ms
                self.fol_until = cycle + int(1.5 * self.ms)
                self.acks_given += 1
        if not master_low and self.m_fall is not None:
            self._master_low((cycle - self.m_fall) / self.ms)
            self.m_fall = None
        if bus == 0 and self.bus == 1:
            if self.last_fall is not None and self.kind is not None:
                tot = (cycle - self.last_fall) / self.ms
                lo, hi = WIN[self.kind][2], WIN[self.kind][3]
                if not lo <= tot <= hi:
                    self.violations.append((self.kind, "total", round(tot, 3)))
            self.last_fall = cycle
        self.bus = bus

    def _master_low(self, ms):
        self.master_lows.append(ms)
        self.kind = "start" if ms > 3.0 else ("one" if ms < 1.05 else "zero")
        lo, hi = WIN[self.kind][0], WIN[self.kind][1]
        if not lo <= ms <= hi:
            self.violations.append((self.kind, "low", round(ms, 3)))
        if self.kind == "start":
            self.started, self.bits, self.n = True, [], 0
        elif self.started:
            if self.n < 9:
                self.bits.append(1 if self.kind == "one" else 0)
            elif self.kind != "one":
                self.violations.append(("ack", "initiator did not send a 1", round(ms, 3)))
            self.n += 1
            if self.n == 10:
                self.bytes.append(int("".join(map(str, self.bits[:8])), 2))
                self.eoms.append(self.bits[8])
                self.bits, self.n = [], 0
                if self.eoms[-1]:
                    self.started, self.kind = False, None


def words(msg):
    out = []
    for i, byte in enumerate(msg):
        out.append((1 if i == 0 else 0) << 10 | byte << 2 | (1 if i == len(msg) - 1 else 0) << 1)
    return out


def run(msgs, div=60, ack=True, source=None, gap_ticks=400):
    scale = FCLK / 1000 * div / 3000                         # clks per ms of the (possibly scaled) run
    fol = CecFollower(scale, ack)
    b = Bench()
    b.devices.append(fol)
    b.add_net("cec", lambda b: fol.bus)
    prog = build("cec_initiator.pasm", DIV=div) if source is None else assemble(source, defines={"DIV": div})
    b.load(0, prog, tx_ring=(0, 16), rx_ring=(16, 16))
    b.host.start(1)
    nblocks = sum(len(m) for m in msgs)
    for m in msgs:
        b.host.tx_push(0, words(m))
    ticks = sum(90 + 480 * len(m) for m in msgs) + gap_ticks
    b.run(int(ticks * div) + 4000)
    got = b.drain_rx(0, nblocks, limit=20_000)
    return b, fol, got, prog


MSG = [0x40, 0x04]                      # TV (0) from playback 4: <Image View On>


def test_message_is_acked_block_by_block():
    b, fol, got, prog = run([MSG])
    assert got == [1, 1]
    assert fol.bytes == MSG and fol.eoms == [0, 1]
    assert fol.violations == [] and fol.acks_given == 2


def test_unacknowledged_message_reports_zero():
    b, fol, got, prog = run([MSG], ack=False)
    assert got == [0, 0] and fol.bytes == MSG and fol.violations == []


def test_two_messages_in_a_row_each_start_with_a_start_bit():
    msgs = [[0x45, 0x70, 0x10, 0x00], [0x04, 0x36]]
    b, fol, got, prog = run(msgs)
    assert got == [1] * 6 and fol.bytes == msgs[0] + msgs[1] and fol.eoms == [0, 0, 0, 1, 0, 1]
    assert fol.violations == []


def test_polling_message_header_only():
    b, fol, got, prog = run([[0x44]])
    assert got == [1] and fol.bytes == [0x44] and fol.eoms == [1]


def test_cec_real_clock_timing():
    """Header-only block at the real 60 MHz clock (div 3000): every low/total time inside the CEC windows."""
    b, fol, got, prog = run([[0x45]], div=3000)
    assert prog.config.div_int == 3000
    assert got == [1] and fol.bytes == [0x45] and fol.violations == []
    ch = b.rec.changes["cec"]
    lows = [(c2 - c1) / 60000 for (c1, v1), (c2, v2) in zip(ch, ch[1:]) if v1 == 0]
    assert abs(lows[0] - 3.7) < 0.01 and abs(lows[1] - 1.5) < 0.01          # start low, first bit (0x45 = 0100 0101: a 0)
    # ACK bit: line low for the follower's 1.5 ms; the initiator's 0.6 ms is inside it
    falls = [c for c, v in ch if v == 0]
    assert abs((falls[2] - falls[1]) / 60000 - 2.4) < 0.01                  # 2.4 ms bit time
    assert abs((falls[1] - falls[0]) / 60000 - 4.5) < 0.01                  # 4.5 ms start bit


@needs_sigrok
@pytest.mark.parametrize("msg", [MSG, [0x45, 0x70, 0x10, 0x00]])
def test_sigrok_cec_decodes_the_frame_and_acks(tmp_path, msg):
    from polyglot.trace import sigrok, write_vcd
    b, fol, got, prog = run([msg])
    vcd = tmp_path / "cec.vcd"
    write_vcd(vcd, b.rec, ["cec"], f_clk=FCLK * 60 / 3000, real=True, start=0)
    out = sigrok(vcd, "cec", "cec=frames:cec=ack:cec=nack:cec=warnings", downsample=1)
    txt = [t for _, t in out]
    assert ":".join(f"{x:02x}" for x in msg) in txt, txt
    assert txt.count("ACK") == len(msg), txt
    assert not any("nack" in t.lower() for t in txt), txt


# ---- planted faults ----------------------------------------------------------------------------
FAULTS = {
    "a one is low 1.0 ms": ("nop [9]                         ; a 1", "nop [17]                        ; a 1"),
    "start bit low 3.0 ms": ("nop [9]                         ; (start low)", "nop [0]                         ; (start low)"),
    "ACK sampled at 2.0 ms": ("nop [7]\n    jmp pin nack", "nop [26]\n    jmp pin nack"),
    "EOM ignored": ("jmp !x more                     ; x holds the EOM bit", "jmp more"),
    "bit time 2.9 ms": ("nop [1]                         ; (one high)", "nop [11]                        ; (one high)"),
}


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new = FAULTS[name]
    src = fw_source("cec_initiator.pasm")
    assert old in src, name
    msgs = [[0x40, 0x04], [0x45, 0x70]]
    b, fol, got, prog = run(msgs, source=src.replace(old, new, 1))
    clean = got == [1] * 4 and fol.bytes == msgs[0] + msgs[1] and not fol.violations
    assert not clean, name
