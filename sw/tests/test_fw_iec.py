"""Commodore serial (IEC) bus talker (``iec_talker.pasm``) against a listener model, decoded by sigrok-cli ``iec``.

The listener is a cycle-based Python model written from the IEC bus description: it answers ATN by pulling DATA low, releases DATA when
ready, answers a talker that waits more than 200 us with the EOI pulse, latches DATA on every rising CLK edge, and acknowledges the
frame by pulling DATA low. It logs every byte with its ATN and EOI state. The bus levels are wired-AND of the chip and the listener.
The sigrok decoder reads the same bus."""
import pytest

from fw_helpers import Bench, build, fw_source, ticks_clks
from fw_models import first_change, sigrok_run
from polyglot.asm import assemble
from polyglot.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
US = 60                                    # clks per us


class Listener:
    def __init__(self, present=True, ack=True, ready_delay_us=30):
        self.present, self.ack, self.ready_delay = present, ack, ready_delay_us
        self.dev_data = 1                  # 0 = the listener pulls DATA low
        self.log = []                      # (byte, atn, eoi)
        self.state = "idle"
        self.t = 0
        self.prev_clk = 1
        self.bits = []
        self.eoi = False
        self.byte_atn = False
        self.widths = []                   # CLK high widths of the bit pulses, in us
        self.rise_t = 0
        self.setups = []                   # time DATA was stable before each rising CLK edge, in us
        self.data_t = 0
        self.prev_data = 0

    @staticmethod
    def chip_low(b, p):
        return (b.oe >> p) & 1

    def bus(self, b):
        d = 0 if (self.chip_low(b, 0) or self.dev_data == 0) else 1
        return d, 0 if self.chip_low(b, 1) else 1, 0 if self.chip_low(b, 2) else 1

    def __call__(self, b, cycle):
        d, clk, atn = self.bus(b)
        b.set_in(0, d)
        b.set_in(1, clk)
        b.set_in(2, atn)
        chip_data_low = self.chip_low(b, 0)
        if chip_data_low != self.prev_data:
            self.data_t = cycle
            self.prev_data = chip_data_low
        rising = clk and not self.prev_clk
        falling = self.prev_clk and not clk
        self.prev_clk = clk
        st = self.state
        if st == "idle":
            if not atn and self.present:
                self.state, self.t = "answer", cycle
        elif st == "answer":                    # ATN: pull DATA low (device present)
            if cycle - self.t >= 50 * US:
                self.dev_data = 0
                self.state = "after"
        elif st == "after":                     # DATA held low until the talker releases CLK
            if clk:
                self.state, self.t = "readywait", cycle
        elif st == "readywait":
            if cycle - self.t >= self.ready_delay * US:
                self.dev_data = 1               # ready for data
                self.state, self.t = "ready", cycle
        elif st == "ready":
            if not clk:
                self.begin(atn)
            elif cycle - self.t > 200 * US:     # the talker waits: EOI pulse
                self.dev_data = 0
                self.eoi = True
                self.state, self.t = "eoi", cycle
        elif st == "eoi":
            if cycle - self.t >= 80 * US:
                self.dev_data = 1
                self.state = "eoiwait"
        elif st == "eoiwait":
            if not clk:
                self.begin(atn)
        elif st == "bits":
            if rising:
                self.setups.append((cycle - self.data_t) / US)
                self.bits.append(0 if chip_data_low else 1)
                self.rise_t = cycle
            if falling and self.bits:
                self.widths.append((cycle - self.rise_t) / US)
                if len(self.bits) == 8:
                    self.state = "frame"
        elif st == "frame":
            if not chip_data_low:               # the talker released DATA after the 8th bit
                self.state, self.t = "ackwait", cycle
        elif st == "ackwait":
            if cycle - self.t >= 20 * US and self.ack:
                byte = sum(v << i for i, v in enumerate(self.bits))
                self.log.append((byte, self.byte_atn, self.eoi))
                self.dev_data = 0               # frame acknowledge
                self.eoi = False
                self.state = "after"

    def begin(self, atn):
        self.state = "bits"
        self.bits = []
        self.byte_atn = not atn


def run(words, listener=None, source=None):
    prog = build("iec_talker.pasm") if source is None else assemble(source)
    lis = listener or Listener()
    b = Bench()
    b.ext_uio = 0b111
    b.devices.append(lis)
    b.add_net("data", lambda bb: lis.bus(bb)[0])
    b.add_net("clk", lambda bb: lis.bus(bb)[1])
    b.add_net("atn", lambda bb: lis.bus(bb)[2])
    b.load(0, prog, tx_ring=(0, 128), rx_ring=(128, 128))
    b.host.tx_push(0, words)
    b.host.start(1)
    b.run(80_000 + len(words) * 2_000 * US)
    return b, lis, b.drain_rx(0, len(words), limit=40000)


def w(byte, atn=False, eoi=False):
    return int(atn) | int(eoi) << 1 | byte << 2


HELLO = [ord(c) for c in "HELLO"]
SEQ = [w(0x28, atn=True), w(0xF0, atn=True)] + [w(c) for c in HELLO[:-1]] + [w(HELLO[-1], eoi=True), w(0x3F, atn=True)]
EXPECT = [(0x28, True, False), (0xF0, True, False)] + [(c, False, False) for c in HELLO[:-1]] + [(HELLO[-1], False, True), (0x3F, True, False)]


def test_real_tick_is_ten_microseconds():
    assert ticks_clks(build("iec_talker.pasm")) == 600


def test_command_and_data_bytes_reach_the_listener_with_atn_and_eoi():
    b, lis, got = run(SEQ)
    assert lis.log == EXPECT
    assert got == [0] * len(SEQ)


def test_bit_timing_meets_the_minimum_times():
    b, lis, got = run(SEQ[:4])
    assert all(60 <= wd <= 100 for wd in lis.widths), lis.widths           # CLK high between 60 and 100 us
    # DATA is stable at least 60 us before every rising CLK edge
    clk = [c for c, v in b.rec.changes["clk"] if v == 1 and c > 100]
    dat = [c for c, v in b.rec.changes["data"] if c > 100]
    for c in clk:
        last = max([d for d in dat if d < c], default=0)
        assert c - last >= 60 * US, (c, last)


def test_no_listener_reports_device_not_present_and_releases_the_bus():
    b, lis, got = run([w(0x28, atn=True)], listener=Listener(present=False))
    assert got == [2]
    assert lis.log == []
    assert b.rec.level_at("atn", b.host.cycle) == 1 and b.rec.level_at("clk", b.host.cycle) == 1


def test_missing_frame_acknowledge_is_reported():
    b, lis, got = run([w(0x28, atn=True)], listener=Listener(ack=False))
    assert got == [1]


def test_slow_ready_within_a_millisecond_is_accepted_and_beyond_is_not():
    b, lis, got = run([w(0x28, atn=True), w(0x41)], listener=Listener(ready_delay_us=700))
    assert got == [0, 0] and lis.log[1] == (0x41, False, False)
    b, lis, got = run([w(0x28, atn=True), w(0x41)], listener=Listener(ready_delay_us=1300))
    assert got[0] == 1                      # even the ATN command byte gets no ready within a millisecond


@needs_sigrok
def test_sigrok_iec_decodes_the_bus(tmp_path):
    b, lis, got = run(SEQ)
    start = first_change(b.rec, "atn", 0) - 100
    out = sigrok_run(tmp_path, b, ["data", "clk", "atn"], "iec:data=data:clk=clk:atn=atn", "iec=items:iec=gpib:iec=eoi",
                     start=start, f_clk=60_000_000, real=True, downsample=60)
    texts = [t for d, t in out]
    items = [texts[i:i + 3] for i in range(0, len(texts) - 2, 3)]
    assert [it[0] for it in items] == ["%02X" % e[0] for e in EXPECT], items
    assert [it[1].strip() for it in items] == ["L8", "O0", "H", "E", "L", "L", "O", "UNL"], items
    assert [it[2].strip() == "EOI" for it in items] == [e[2] for e in EXPECT], items


FAULTS = {
    "bits MSB first": ("    out_shift_right=1", "    out_shift_right=0"),
    "bit set up too late": ("    nop [6]                         ; setup 70 us", "    nop                             ; setup 70 us"),
    "CLK high too short": ("    nop [6]                         ; CLK high 70 us", "    nop [1]                         ; CLK high 70 us"),
    "EOI pulse not waited for": ("    setr tmr, 100                   ; EOI: the talker keeps CLK released; after 200 us the listener pulls DATA low for 60 us or more\n    wait 0 pin 0 timeout noack\n    setr tmr, 100\n    wait 1 pin 0 timeout noack\n    jmp go", "    jmp go"),
    "ATN never asserted": ("    or y, 4\n    mov pindirs, y                  ; ATN low", "    or y, 0\n    mov pindirs, y                  ; ATN low"),
    "1 and 0 swapped": ("    and y, 6                        ; a 1: release DATA", "    or y, 1                         ; a 1: release DATA"),
}


def scenario_ok(source):
    seq = [w(0x28, atn=True), w(0xA5), w(0x5A, eoi=True)]
    try:
        b, lis, got = run(seq, source=source)
    except Exception:
        return False
    ok = lis.log == [(0x28, True, False), (0xA5, False, False), (0x5A, False, True)] and got == [0, 0, 0]
    return ok and all(60 <= wd <= 100 for wd in lis.widths) and all(sp >= 60 for sp in lis.setups)


def test_good_firmware_passes_the_fault_scenario():
    assert scenario_ok(fw_source("iec_talker.pasm"))


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new = FAULTS[name]
    src = fw_source("iec_talker.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    assert not scenario_ok(bad), name
