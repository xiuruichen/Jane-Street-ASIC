"""STM8 SWIM host firmware (``swim_host.pasm``) against sigrok ``swim`` and an independent target model.
Real 60 MHz clock, tick 3.75 clks (SWIM clock 8 MHz = HSI 16 MHz / 2, UM0470).

Oracles:
* sigrok-cli ``swim`` decodes the bus trace: enter sequence, sync frame, command names, byte counts, addresses and the
  bytes written and read. The decoder shipped with libsigrokdecode 0.5.x raises AttributeError (``samplerate``) in
  ``start()`` when it is run from sigrok-cli, so ``swim_decoder_dir`` copies it to a temporary directory under the id
  ``swimfix`` with exactly one change: the samplerate check moves from ``start`` to the top of ``decode``. The decoding
  logic is untouched.
* ``SwimTarget`` is a target model written from UM0470: it needs the enter sequence (16 us low, 4 pulses at 1 kHz, 4 at
  2 kHz) before it answers with a 128 clock sync frame, classifies host bits by their low time, checks even parity,
  ACKs or NACKs, keeps a byte memory (WOTF and ROTF) and sends target bytes with start bit 1 and a host ACK. It records
  every host bit period and low time. Timing is checked on the chip pin itself (``host`` net)."""
import os
import re
import shutil
from functools import lru_cache
from pathlib import Path

import pytest

from fw_helpers import Bench, build, fw_source
from fw_models import first_change, sigrok_run
from lyrebird.asm import assemble
from lyrebird.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
TICK = 3.75                     # clks (62.5 ns)
BIT = 165                       # 44 ticks = 22 SWIM clocks
ONE_LOW, ZERO_LOW = 15, 150     # 4 and 40 ticks
SYNC_LOW = 960                  # 128 SWIM clocks of 125 ns = 16 us


# ---------------------------------------------------------------------------------------------- host words
def w_enter():
    return 0


def w_sync():
    return 1 << 29


def w_cmd(c):
    return 2 << 29 | c << 21


def w_byte(v):
    return 3 << 29 | v << 21


def w_read():
    return 4 << 29


def wotf(addr, data):
    return [w_cmd(2), w_byte(len(data)), w_byte(addr >> 16 & 0xFF), w_byte(addr >> 8 & 0xFF), w_byte(addr & 0xFF)] + \
        [w_byte(d) for d in data]


def rotf(addr, n):
    return [w_cmd(1), w_byte(n), w_byte(addr >> 16 & 0xFF), w_byte(addr >> 8 & 0xFF), w_byte(addr & 0xFF)] + \
        [w_read()] * n


# ---------------------------------------------------------------------------------------------- target model
class SwimTarget:
    def __init__(self, on=False, silent=False, nack_frames=(), bad_parity=(), ack_gap=30, mem=None):
        self.on, self.silent = on, silent
        self.nack_frames, self.bad_parity, self.ack_gap = set(nack_frames), set(bad_parity), ack_gap
        self.mem = dict(mem or {})
        self.log: list = []
        self.periods: list[int] = []        # fall to fall of consecutive host bits of one frame
        self.lows: list[int] = []           # every host low time in a frame
        self.errors: list[str] = []
        self.host_acks: list[int] = []
        self.st = "CMD"
        self.nframes = 0
        self.nread = 0
        self.bus = 1
        self.now = 0
        self.prev_low = False
        self.fall_t = self.rise_t = self.width = None
        self.drive_until = -1
        self.g = self.proc()
        self.cond = self._adv(None, first=True)

    # coroutine plumbing: the generator yields ("fall",) ("rise",) ("until", t) ("drive", n)
    def _adv(self, val, first=False):
        for _ in range(8):
            c = next(self.g) if first else self.g.send(val)
            first = False
            if c[0] == "drive":
                self.drive_until = self.now + c[1]
                c = ("until", self.drive_until)
            if c[0] == "until" and self.now >= c[1]:
                val = self.now
                continue
            return c
        return c

    def __call__(self, b, cycle):
        self.now = cycle
        host_low = b.driven(0) and b.pin(0) == 0
        fell = host_low and not self.prev_low
        rose = self.prev_low and not host_low
        if fell:
            self.fall_t = cycle
        if rose:
            self.rise_t, self.width = cycle, cycle - self.fall_t
        self.prev_low = host_low
        k = self.cond[0]
        if k == "fall" and fell:
            self.cond = self._adv(cycle)
        elif k == "rise" and rose:
            self.cond = self._adv(self.width)
        elif k == "until" and cycle >= self.cond[1]:
            self.cond = self._adv(cycle)
        self.bus = 0 if host_low or cycle < self.drive_until else 1
        b.set_in(0, self.bus)

    # ------------------------------------------------------------------ protocol
    def proc(self):
        while True:
            if self.on:
                yield from self.frame()
            else:
                yield from self.entry()

    def entry(self):
        rises = []
        while not self.on:
            w = yield ("rise",)
            t = self.rise_t
            if rises and t - rises[-1][0] > 150_000:
                rises = []
            rises.append((t, w))
            rises = rises[-9:]
            if len(rises) == 9 and self.entry_ok(rises) and not self.silent:
                self.log.append("enter")
                yield ("until", self.now + 2400)               # 40 us
                yield ("drive", SYNC_LOW)
                self.on, self.st = True, "CMD"

    @staticmethod
    def entry_ok(rises):
        if not 720 <= rises[0][1] <= 2400:                      # the initial low is about 16 us
            return False
        per = [b[0] - a[0] for a, b in zip(rises, rises[1:])]
        return all(0.95 * 60_000 <= p <= 1.05 * 60_000 for p in per[:4]) and \
            all(0.95 * 30_000 <= p <= 1.05 * 30_000 for p in per[4:])

    def host_bits(self, n):
        bits, falls = [], []
        for _ in range(n + 2):
            w = yield ("rise",)
            if w > 500:
                return "sync"
            falls.append(self.fall_t)
            self.lows.append(w)
            bits.append(1 if w < 75 else 0)
        return bits, falls

    def frame(self):
        if self.st == "READ":
            yield from self.send_byte()
            return
        n = 3 if self.st == "CMD" else 8
        r = yield from self.host_bits(n)
        if r == "sync":
            self.st = "CMD"
            self.log.append("sync")
            return
        bits, falls = r
        self.periods += [b - a for a, b in zip(falls, falls[1:])]
        start, data, par = bits[0], bits[1:1 + n], bits[1 + n]
        val = int("".join(map(str, data)), 2)
        good = (start + sum(data) + par) % 2 == 0 and start == 0 and (self.st != "CMD" or val in (0, 1, 2)) \
            and self.nframes not in self.nack_frames
        self.nframes += 1
        if self.silent:
            return
        yield ("until", falls[-1] + BIT + self.ack_gap)
        yield ("drive", ONE_LOW if good else ZERO_LOW)
        if not good:
            self.log.append(("nack", self.st, val))
            return
        if self.st == "CMD":
            self.log.append(("cmd", val))
            if val:
                self.st, self.cmd = "N", val
        elif self.st == "N":
            self.n, self.ab, self.st = val, [], "A"
            self.log.append(("n", val))
        elif self.st == "A":
            self.ab.append(val)
            if len(self.ab) == 3:
                self.addr = self.ab[0] << 16 | self.ab[1] << 8 | self.ab[2]
                self.log.append(("addr", self.addr))
                self.st = "D" if self.cmd == 2 else "READ"
        else:
            self.mem[self.addr] = val
            self.log.append(("wr", self.addr, val))
            self.addr += 1
            self.n -= 1
            if self.n == 0:
                self.st = "CMD"

    def send_byte(self):
        yield ("until", self.now + 230)
        data = self.mem.get(self.addr, 0xFF)
        bits = [1] + [data >> (7 - i) & 1 for i in range(8)]
        par = (sum(bits)) % 2                                   # even, the start bit counted
        if self.nread in self.bad_parity:
            par ^= 1
        for bit in bits + [par]:
            t0 = self.now
            yield ("drive", ONE_LOW if bit else ZERO_LOW)
            yield ("until", t0 + BIT)
        w = yield ("rise",)
        self.host_acks.append(1 if w < 75 else 0)
        self.log.append(("rd", self.addr, data))
        self.nread += 1
        self.addr += 1
        self.n -= 1
        if self.n == 0:
            self.st = "CMD"


# ---------------------------------------------------------------------------------------------- bench
def run_swim(words, target, nrx, source=None, limit=3_000_000):
    prog = build("swim_host.pasm") if source is None else assemble(source)
    b = Bench(n=1)
    b.devices.append(target)
    b.add_net("swim", lambda b: target.bus)
    b.add_net("host", lambda b: 0 if (b.driven(0) and b.pin(0) == 0) else 1)
    b.load(0, prog, tx_ring=(0, 64), rx_ring=(64, 64))
    b.host.tx_push(0, words)
    b.host.start(1)
    t0 = b.host.cycle
    rx = b.drain_rx(0, nrx, limit=limit)
    return b, rx, t0


def host_lows(b, t0=0):
    """[(start_clk, width_clks)] of the low pulses of the chip pin."""
    ch = [(c, v) for c, v in b.rec.changes["host"] if c >= t0]
    out = []
    for (c0, v0), (c1, v1) in zip(ch, ch[1:]):
        if v0 == 0 and v1 == 1:
            out.append((c0, c1 - c0))
    return out


SESSION = [w_enter()] + wotf(0x005230, [0xA5, 0x5A]) + rotf(0x005230, 2) + [w_sync()] + wotf(0x7F00, [0xFF]) + \
    rotf(0x7F00, 1) + [w_cmd(0)]
SESSION_RX = [1] + [1] * 7 + [1] * 5 + [0xA5, 0x5A] + [1] + [1] * 6 + [1] * 5 + [0xFF] + [1]
SESSION_LOG = ["enter", ("cmd", 2), ("n", 2), ("addr", 0x5230), ("wr", 0x5230, 0xA5), ("wr", 0x5231, 0x5A),
               ("cmd", 1), ("n", 2), ("addr", 0x5230), ("rd", 0x5230, 0xA5), ("rd", 0x5231, 0x5A), "sync",
               ("cmd", 2), ("n", 1), ("addr", 0x7F00), ("wr", 0x7F00, 0xFF),
               ("cmd", 1), ("n", 1), ("addr", 0x7F00), ("rd", 0x7F00, 0xFF), ("cmd", 0)]


@lru_cache(maxsize=None)
def session():
    t = SwimTarget()
    b, rx, t0 = run_swim(SESSION, t, len(SESSION_RX))
    return b, rx, t0, t


def test_session_words_and_target_log():
    b, rx, t0, t = session()
    assert not b.chip.wr_err
    assert rx == SESSION_RX
    assert t.log == SESSION_LOG
    assert t.mem == {0x5230: 0xA5, 0x5231: 0x5A, 0x7F00: 0xFF}
    assert not t.errors
    assert t.host_acks == [1, 1, 1]


def test_host_bit_timing_is_exact_to_the_tick():
    b, rx, t0, t = session()
    # every host bit: low 4 ticks (30 clks) for a 1, 40 ticks (300 clks) for a 0; fall to fall 44 ticks (330 clks)
    assert t.lows and set(t.lows) <= set(range(ONE_LOW - 4, ONE_LOW + 5)) | set(range(ZERO_LOW - 4, ZERO_LOW + 5))
    assert t.periods and all(abs(p - BIT) <= 4 for p in t.periods), sorted(set(t.periods))


def test_enter_sequence_and_sync_frame_timing():
    b, rx, t0, t = session()
    lows = host_lows(b, t0)
    first = lows[0]
    assert abs(first[1] - 960) <= 8                              # 16 us, 256 ticks
    pulses = lows[1:9]
    assert [abs(w - 30_000) <= 8 for _, w in pulses[:4]] == [True] * 4          # 500 us low, 1 kHz pulses
    assert [abs(w - 15_000) <= 8 for _, w in pulses[4:8]] == [True] * 4         # 250 us low, 2 kHz pulses
    rises = [s0 + w for s0, w in lows[:9]]                      # the enter sequence is judged rise to rise
    periods = [y - x for x, y in zip(rises, rises[1:])]
    assert [abs(p - 60_000) <= 8 for p in periods[:4]] == [True] * 4
    assert [abs(p - 30_000) <= 8 for p in periods[4:]] == [True] * 4
    syncs = [w for _, w in lows[9:] if 500 < w < 5000]
    assert syncs and all(abs(w - SYNC_LOW) <= 8 for w in syncs), syncs         # host sync frame: 128 SWIM clocks


# ---------------------------------------------------------------------------------------------- sigrok
def swim_decoder_dir(tmp_path):
    """libsigrokdecode's swim decoder with the samplerate check moved from start() to decode()."""
    for base in ("/usr/share/libsigrokdecode/decoders", "/usr/local/share/libsigrokdecode/decoders"):
        if (Path(base) / "swim" / "pd.py").exists():
            break
    else:
        pytest.skip("swim decoder not found")
    dst = tmp_path / "swimdec" / "swimfix"
    shutil.copytree(Path(base) / "swim", dst)
    pd = (dst / "pd.py").read_text()
    pd = pd.replace("id = 'swim'", "id = 'swimfix'")
    assert "\n        if not self.samplerate:" in pd and "    def decode(self):\n        while True:" in pd
    pd = pd.replace("\n        if not self.samplerate:", "\n    def late(self):\n        if not self.samplerate:", 1)
    pd = pd.replace("    def decode(self):\n        while True:", "    def decode(self):\n        self.late()\n        while True:", 1)
    (dst / "pd.py").write_text(pd)
    return tmp_path / "swimdec"


def swim_annotations(tmp_path, b, t0):
    os.environ["SIGROKDECODE_DIR"] = str(swim_decoder_dir(tmp_path))
    try:
        start = max(0, t0 - 100)
        a = sigrok_run(tmp_path, b, ["swim"], "swimfix:swim=swim",
                       "swimfix=enterseq:cmd:bytes:address:data-write:ack:nack", start=start, real=True,
                       downsample=100)
        r = sigrok_run(tmp_path, b, ["swim"], "swimfix:swim=swim", "swimfix=data-read", start=start, real=True,
                       downsample=100, name="r.vcd")
    finally:
        os.environ.pop("SIGROKDECODE_DIR", None)
    return [t for _, t in a], [t for _, t in r]


@needs_sigrok
def test_sigrok_swim_decodes_the_whole_session(tmp_path):
    b, rx, t0, t = session()
    ann, rd = swim_annotations(tmp_path, b, t0)
    core = [x for x in ann if x != "ack"]
    # the 16 us low that starts the enter sequence is as long as a sync frame, so the decoder reports it as one too
    exp = ["synchronization frame", "enter sequence", "synchronization frame",
           "write on-the-fly", "byte count 0x02", "address 0x005230", "0xa5", "0x5a",
           "read on-the-fly", "byte count 0x02", "address 0x005230",
           "synchronization frame",
           "write on-the-fly", "byte count 0x01", "address 0x007f00", "0xff",
           "read on-the-fly", "byte count 0x01", "address 0x007f00",
           "system reset"]
    assert core == exp, core
    assert rd == ["0xa5", "0x5a", "0xff"], rd
    # one ack per ACKed frame: 7 + 5 + 6 + 5 + 1 host frames and 3 target bytes acknowledged by the host
    assert ann.count("ack") == 7 + 5 + 6 + 5 + 1 + 3, ann.count("ack")
    assert "nack" not in ann


# ---------------------------------------------------------------------------------------------- protocol corner cases
def test_no_target_enter_and_frames_time_out():
    t = SwimTarget(silent=True)
    b, rx, _ = run_swim([w_enter(), w_cmd(1), w_byte(0x12), w_read()], t, 4)
    assert rx == [0, 2, 2, 0x200]


def test_nack_is_reported():
    t = SwimTarget(on=True, nack_frames={1})        # the byte count frame is NACKed
    b, rx, _ = run_swim([w_cmd(2), w_byte(1)], t, 2)
    assert rx == [1, 0]
    assert t.log == [("cmd", 2), ("nack", "N", 1)]


def test_target_parity_error_sets_bit_8():
    t = SwimTarget(on=True, mem={0x10: 0x3C, 0x11: 0xC3}, bad_parity={1})
    words = [w_cmd(1), w_byte(2), w_byte(0), w_byte(0), w_byte(0x10), w_read(), w_read()]
    b, rx, _ = run_swim(words, t, 7)
    assert rx == [1, 1, 1, 1, 1, 0x3C, 0xC3 | 0x100]
    assert t.host_acks == [1, 1]


def test_read_walks_every_byte_value():
    mem = {i: (i * 37 + 11) & 0xFF for i in range(16)}
    t = SwimTarget(on=True, mem=mem)
    words = rotf(0, 16)
    b, rx, _ = run_swim(words, t, 5 + 16)
    assert rx[5:] == [mem[i] for i in range(16)] and rx[:5] == [1] * 5


def test_write_walks_every_byte_value_with_parity():
    data = [0x00, 0xFF, 0x01, 0x80, 0x55, 0xAA, 0x0F, 0xF0, 0x7E, 0x81]
    t = SwimTarget(on=True)
    b, rx, _ = run_swim(wotf(0x123456, data), t, 5 + len(data))
    assert rx == [1] * (5 + len(data))
    assert [t.mem[0x123456 + i] for i in range(len(data))] == data
    assert not [x for x in t.log if x[0] == "nack"]


# ---------------------------------------------------------------------------------------------- planted faults
FAULTS = {
    "parity not accumulated (one path)": ("    xor x, 1                        ; parity of the ones\n", "    nop\n"),
    "even parity wrong: start with odd": ("bytef:\n    set x, 0 ", "bytef:\n    set x, 1 "),
    "bit 1 low too long": ("    set pindirs, 1 [2]\n    xor x, 1", "    set pindirs, 1 [5]\n    xor x, 1"),
    "target ACK sampled after a 0 has ended": ("    nop [7]\n    jmp pin got", "    nop [31]\n    nop [15]\n    jmp pin got"),
    "target byte sampled during the start of the bit": ("    wait 0 pin 0 timeout rto\n    nop [8]", "    wait 0 pin 0 timeout rto\n    nop"),
    "read parity not accumulated": ("    xor x, y\n    in y, 1", "    nop\n    in y, 1"),
    "second pulse group at 1 kHz": (".define NH2 3997", ".define NH2 7997"),
    "prep paths unbalanced (data path one tick long)": ("    out isr, 1                      ; next data bit", "    out isr, 1 [1]                  ; next data bit"),
    "enter without the 16 us low": ("    set x, 253\ne0:", "    set x, 5\ne0:"),
}


def fault_scenario(source):
    """A short session (the target is already on, so the enter sequence is not repeated) with one NACK frame."""
    t = SwimTarget(on=True, mem={0x20: 0xC5, 0x21: 0x3A}, nack_frames={13}, bad_parity={1})
    words = wotf(0x4000, [0x96, 0x69]) + rotf(0x20, 2) + [w_cmd(2), w_byte(1)]
    try:
        b, rx, _ = run_swim(words, t, 5 + 2 + 5 + 2 + 2, source=source, limit=400_000)
    except Exception:
        return False
    exp = [1] * 7 + [1] * 5 + [0xC5, 0x3A | 0x100] + [1, 0]
    ok = rx == exp and t.mem.get(0x4000) == 0x96 and t.mem.get(0x4001) == 0x69
    lows = set(t.lows)
    ok = ok and bool(lows) and lows <= set(range(12, 19)) | set(range(147, 154))
    ok = ok and all(abs(p - BIT) <= 4 for p in t.periods)
    return ok


def entry_scenario(source):
    t = SwimTarget()
    try:
        b, rx, _ = run_swim([w_enter()], t, 1, source=source, limit=600_000)
    except Exception:
        return False
    return rx == [1] and t.log == ["enter"]


def test_good_firmware_passes_the_fault_scenarios():
    src = fw_source("swim_host.pasm")
    assert fault_scenario(src)
    assert entry_scenario(src)


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new = FAULTS[name]
    src = fw_source("swim_host.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    scenario = entry_scenario if name.startswith(("second pulse", "enter without")) else fault_scenario
    assert not scenario(bad), name
