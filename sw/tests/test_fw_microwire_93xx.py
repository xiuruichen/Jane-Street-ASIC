"""Microwire master for 93C46 at the real 60 MHz clock. Oracles: sigrok ``microwire`` + ``eeprom93xx``
on the bus trace, and a 93C46 model written from the data sheet (self-model); planted faults (write
without EWEN, busy forever) must be visible."""
import pytest

from fw_helpers import Bench, build
from polyglot.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
US = 60


class Eeprom93C46:
    """x16 organisation, 6 address bits. Samples DI on SK rising edges while CS is high."""

    def __init__(self, busy_us=400, stuck_busy=False):
        self.mem = [0xFFFF] * 64
        self.ewen = False
        self.cs = self.sk = 0
        self.bits = []
        self.out = None          # (word, index) while a read is in progress
        self.do = 1
        self.pending = None      # programming to start at CS falling
        self.busy_until = 0
        self.busy_us = 10**9 if stuck_busy else busy_us     # stuck: a write never finishes
        self.stuck = False
        self.log = []

    def cs_rise(self, now):
        self.bits, self.out = [], None
        self.do = 1
        if self.pending is None and (self.stuck or now < self.busy_until):
            self.do = 0

    def cs_fall(self, now):
        if self.pending is not None and len(self.bits) == self.pending[1]:
            op, addr, data = self.pending[0]
            if self.ewen:
                if op == "write":
                    self.mem[addr] = data
                elif op == "erase":
                    self.mem[addr] = 0xFFFF
                elif op == "eral":
                    self.mem = [0xFFFF] * 64
                self.busy_until = now + self.busy_us * US
            self.log.append((op, addr, data, self.ewen))
        self.pending = None
        self.do = 1

    def rising(self, di, now):
        self.bits.append(di)
        n = len(self.bits)
        if self.out is not None:
            w, k = self.out
            self.do = w >> (15 - k) & 1
            k += 1
            if k == 16:
                k, w = 0, self.mem[(self.out_addr + 1) % 64]
                self.out_addr = (self.out_addr + 1) % 64
            self.out = (w, k)
            return
        # find the start bit
        while self.bits and self.bits[0] == 0:
            self.bits.pop(0)
        n = len(self.bits)
        if n == 9:
            op = self.bits[1] << 1 | self.bits[2]
            addr = int("".join(map(str, self.bits[3:9])), 2)
            if op == 2:
                self.out_addr = addr
                self.out = (self.mem[addr], 0)
                self.do = 0                           # dummy bit
            elif op == 3:
                self.pending = (("erase", addr, 0xFFFF), 9)
            elif op == 0:
                sub = addr >> 4
                if sub == 3:
                    self.ewen = True
                elif sub == 0:
                    self.ewen = False
                elif sub == 2:
                    self.pending = (("eral", 0, 0xFFFF), 9)
                self.log.append(("ewen/ewds/eral", addr, 0, self.ewen))
        elif n == 25 and self.bits[1] == 0 and self.bits[2] == 1:
            addr = int("".join(map(str, self.bits[3:9])), 2)
            self.pending = (("write", addr, int("".join(map(str, self.bits[9:25])), 2)), 25)

    def __call__(self, b, cycle):
        cs, sk, di = b.pin(0), b.pin(1), b.pin(2)
        if cs and not self.cs:
            self.cs_rise(cycle)
        if not cs and self.cs:
            self.cs_fall(cycle)
        if cs and sk and not self.sk:
            self.rising(di, cycle)
        if cs and self.pending is None and self.out is None and len(self.bits) == 0:   # status polling
            self.do = 0 if (self.stuck or cycle < self.busy_until) else 1
        self.cs, self.sk = cs, sk
        b.set_in(8, self.do)


def cmd_words(n, bits, m):
    return [n << 26 | m << 20, bits << (32 - n)]


def read_cmd(addr):
    return cmd_words(9, 0b110 << 6 | addr, 16)


def write_cmd(addr, data):
    return cmd_words(25, (0b101 << 6 | addr) << 16 | data, 0)


EWEN = cmd_words(9, 0b100110000, 0)
EWDS = cmd_words(9, 0b100000000, 0)
ERASE = lambda a: cmd_words(9, 0b111 << 6 | a, 0)


def run(words, replies, model=None, limit=400_000):
    model = model or Eeprom93C46()
    b = Bench()
    for name, fn in (("cs", lambda b: b.pin(0)), ("sk", lambda b: b.pin(1)), ("di", lambda b: b.pin(2)),
                     ("do", lambda b: b.ext_ui & 1)):
        b.add_net(name, fn)
    b.devices.append(model)
    b.load(0, build("microwire_93xx.pasm"), tx_ring=(0, 64), rx_ring=(64, 16))
    b.host.start(1)
    b.host.tx_push(0, words)
    got = b.drain_rx(0, replies, limit=limit)
    b.run(2000)
    return b, got, model


def test_write_read_with_ewen_and_timing():
    words = EWEN + write_cmd(5, 0xBEEF) + write_cmd(63, 0x1234) + read_cmd(5) + read_cmd(63) + read_cmd(6)
    b, got, m = run(words, 6)
    assert got == [1, 1, 1, 0xBEEF, 0x1234, 0xFFFF]
    assert m.mem[5] == 0xBEEF and m.mem[63] == 0x1234
    assert [e[0] for e in m.log if e[0] == "write"] == ["write", "write"]
    sk = [(c, v) for c, v in b.rec.changes["sk"] if v == 1]
    gaps = [c2 - c1 for (c1, _), (c2, _) in zip(sk, sk[1:]) if c2 - c1 < 10 * US]
    assert min(gaps) >= 5 * US - 2 and max(gaps) <= 7 * US + 2, (min(gaps), max(gaps))   # 200 kHz commands, 143 kHz reads


def test_erase_and_ewds_block_writes():
    words = EWEN + write_cmd(1, 0x00FF) + ERASE(1) + read_cmd(1) + EWDS + write_cmd(2, 0xAAAA) + read_cmd(2)
    b, got, m = run(words, 7)
    assert got[3] == 0xFFFF                       # erased
    assert got[6] == 0xFFFF                       # EWDS: the planted write without write-enable is ignored
    assert m.mem[2] == 0xFFFF


def test_planted_write_without_ewen_is_visible_in_readback():
    b, got, m = run(write_cmd(9, 0x1111) + read_cmd(9), 2)
    assert got[1] == 0xFFFF != 0x1111


def test_busy_forever_reports_timeout():
    b, got, m = run(EWEN + write_cmd(3, 0x5555), 2, model=Eeprom93C46(stuck_busy=True), limit=1_800_000)
    assert got[0] == 1 and got[1] == 0           # EWEN is instant; the write never becomes ready


def test_sequential_read_of_consecutive_words():
    m = Eeprom93C46()
    m.mem[10], m.mem[11] = 0x0F0F, 0xF0F0
    words = cmd_words(9, 0b110 << 6 | 10, 32)
    b, got, m = run(words, 1, model=m)
    assert got == [0x0F0FF0F0]


@needs_sigrok
def test_agrees_with_sigrok_microwire_and_eeprom93xx(tmp_path):
    from polyglot.trace import sigrok, write_vcd
    words = EWEN + write_cmd(5, 0xBEEF) + read_cmd(5)
    b, got, m = run(words, 3)
    vcd = tmp_path / "mw.vcd"
    write_vcd(vcd, b.rec, ["cs", "sk", "di", "do"], real=True, start=1000)
    out = sigrok(vcd, "microwire:cs=cs:sk=sk:si=di:so=do,eeprom93xx:addresssize=6:wordsize=16",
                 "eeprom93xx=si-data:so-data:warning")
    txt = " | ".join(t for _, t in out)
    assert "beef" in txt.lower() and "warning" not in txt.lower(), txt
    low = txt.lower()
    assert "write enable" in low and "write word" in low and "read word" in low, txt
    assert low.count("0xbeef") == 2 and "address: 0x0005" in low
