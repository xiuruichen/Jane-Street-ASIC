"""AVR PDI host firmware (``pdi_host.pasm``) against sigrok ``avr_pdi`` and an independent target model.
Real 60 MHz clock, tick 4 clks, PDI_CLK 3.75 MHz.

Oracles:
* sigrok-cli ``avr_pdi`` on PDI_CLK and PDI_DATA: samples DATA on rising clock edges, checks parity and stop bits of every
  frame and decodes the PDI instructions (KEY, STCS, LDCS, LDS, STS, LD, ST, REPEAT, BREAK) with host and device data.
* ``PdiTarget`` is a pin-level target model written from the ATxmega PDI description (AVR1612 / the A manual): it
  samples DATA on rising edges, rejects frames with bad parity or a low stop bit, parses the instruction set, keeps a
  register file and a byte memory, answers reads with frames it drives after the falling clock edge, and records a
  collision if both sides drive DATA to different levels."""
import pytest

from fw_helpers import Bench, build, fw_source
from fw_models import sigrok_run
from polyglot.asm import assemble
from polyglot.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
NVM_KEY = [0xFF, 0x88, 0xD8, 0xCD, 0x45, 0xAB, 0x89, 0x12]     # 0x1289AB45CDD888FF, least significant byte first


def w_send(b):
    return b << 2


def w_recv():
    return 1


def w_break():
    return 2


def w_idle(n):
    return 3 | (n - 1) << 2


def par(b):
    return bin(b).count("1") & 1


class PdiTarget:
    GUARDS = {0: 128, 1: 64, 2: 32, 3: 16, 4: 8, 5: 4, 6: 2, 7: 2}     # CTRL.GUARDTIME bits 2:0: idle bits before a reply

    def guard(self):
        return self.GUARDS[self.regs.get(2, 0) & 7]

    def __init__(self, mem=None, regs=None, bad_par=()):
        self.mem = dict(mem or {})
        self.regs = dict(regs or {0: 0x00})
        self.bad_par = set(bad_par)
        self.errors: list[str] = []
        self.bytes: list[int] = []               # every byte accepted from the host
        self.log: list = []
        self.bus = 1
        self.clk = 1
        self.rx: list[int] = []                  # bits of the frame being received (after the start bit)
        self.in_frame = False
        self.zeros = 0
        self.brk = False
        self.tx: list[int] = []                  # bits to drive
        self.txq: list[int] = []                 # reply bytes not yet framed
        self.drive = None
        self.wait = 0
        self.replies = 0
        self.st = "OP"
        self.ptr = 0
        self.rep = 0
        self.key_ok = False

    def __call__(self, b, cycle):
        clk = b.pin(0) if b.driven(0) else 1
        host_data = b.pin(1) if b.driven(1) else 1
        if self.drive is not None and b.driven(1) and b.pin(1) != self.drive:
            self.errors.append(f"collision at {cycle}")
        data = host_data if self.drive is None else self.drive & host_data
        if clk and not self.clk:                           # rising edge
            self.rise(host_data if self.drive is None else self.drive)
        elif self.clk and not clk:                         # falling edge
            self.fall()
        self.clk = clk
        self.bus = host_data if self.drive is None else self.drive & host_data
        b.set_in(1, self.bus)

    # --- bit level
    def fall(self):
        if self.tx:
            self.drive = self.tx.pop(0)
        elif self.txq and not self.in_frame:
            self.wait += 1
            if self.wait >= self.guard():
                byte = self.txq.pop(0)
                p = par(byte) ^ (1 if self.replies in self.bad_par else 0)
                self.replies += 1
                bits = [0] + [byte >> i & 1 for i in range(8)] + [p, 1, 1]
                self.drive = bits.pop(0)
                self.tx = bits
                self.wait = 0

    def rise(self, level):
        if self.drive is not None:
            if not self.tx:                                # the last bit of the reply is on the line: release
                self.drive = None
            return
        if level == 0:
            if self.brk:
                return
            self.zeros += 1
            if self.zeros == 12:
                self.log.append("break")
                self.st, self.rep, self.in_frame, self.rx, self.txq, self.brk = "OP", 0, False, [], [], True
                return
        else:
            self.zeros, self.brk = 0, False
        if not self.in_frame:
            if level == 0:
                self.in_frame, self.rx = True, []
            return
        self.rx.append(level)
        if len(self.rx) == 11:                             # 8 data, parity, 2 stop
            self.in_frame = False
            d = sum(self.rx[i] << i for i in range(8))
            if par(d) != self.rx[8]:
                self.errors.append(f"parity error on {d:#04x}")
            elif self.rx[9] != 1 or self.rx[10] != 1:
                self.errors.append(f"stop bit error on {d:#04x}")
            else:
                self.bytes.append(d)
                self.byte(d)

    # --- instruction level
    @staticmethod
    def le(bs):
        return sum(v << (8 * i) for i, v in enumerate(bs))

    def read_mem(self, addr, n):
        return [self.mem.get(addr + i, 0) for i in range(n)]

    def byte(self, d):
        if self.st == "OP":
            op, aw, dw = d >> 5, ((d >> 2) & 3) + 1, (d & 3) + 1
            self.op, self.d, self.aw, self.dw, self.got = op, d, aw, dw, []
            if op == 4:
                self.txq += [self.regs.get(d & 15, 0)]
                self.log.append(("ldcs", d & 15))
            elif op == 0:
                self.st, self.need = "LDSA", aw
            elif op == 2:
                self.st, self.need = "STSA", aw + dw
            elif op == 1:
                n = (1 + self.rep) if (d >> 2 & 3) != 2 else 1
                self.rep = 0
                self.log.append(("ld", d >> 2 & 3, n))
                for _ in range(n):
                    if d >> 2 & 3 == 2:
                        self.txq += [(self.ptr >> (8 * i)) & 0xFF for i in range(dw)]
                    else:
                        self.txq += self.read_mem(self.ptr, dw)
                        if d >> 2 & 3 == 1:
                            self.ptr += dw
            elif op == 3:
                self.cnt = 1 if (d >> 2 & 3) == 2 else 1 + self.rep
                self.rep = 0
                self.st, self.need = "ST", dw * self.cnt
            elif op == 6:
                self.st, self.need = "STCS", 1
            elif op == 5:
                self.st, self.need = "REP", dw
            elif op == 7:
                self.st, self.need = "KEY", 8
            return
        self.got.append(d)
        if len(self.got) < self.need:
            return
        st, self.st = self.st, "OP"
        g = self.got
        if st == "LDSA":
            self.log.append(("lds", self.le(g)))
            self.txq += self.read_mem(self.le(g), self.dw)
        elif st == "STSA":
            addr = self.le(g[:self.aw])
            for i, v in enumerate(g[self.aw:]):
                self.mem[addr + i] = v
            self.log.append(("sts", addr, g[self.aw:]))
        elif st == "ST":
            if (self.d >> 2 & 3) == 2:
                self.ptr = self.le(g)
                self.log.append(("stptr", self.ptr))
            else:
                for i, v in enumerate(g):
                    self.mem[self.ptr + i] = v
                self.log.append(("st", self.ptr, list(g)))
                if (self.d >> 2 & 3) == 1:
                    self.ptr += len(g)
        elif st == "STCS":
            self.regs[self.d & 15] = g[0]
            self.log.append(("stcs", self.d & 15, g[0]))
        elif st == "REP":
            self.rep = self.le(g)
            self.log.append(("rep", self.rep))
        elif st == "KEY":
            self.key_ok = g == NVM_KEY
            if self.key_ok:
                self.regs[0] = self.regs.get(0, 0) | 0x02          # NVMEN
            self.log.append(("key", self.key_ok))


def run_pdi(words, target, nrx, source=None, limit=200_000):
    prog = build("pdi_host.pasm") if source is None else assemble(source)
    b = Bench(n=1)
    b.devices.append(target)
    b.add_net("clk", lambda b: b.pin(0) if b.driven(0) else 1)
    b.add_net("data", lambda b: target.bus)
    b.load(0, prog, tx_ring=(0, 128), rx_ring=(128, 64))
    b.host.tx_push(0, words)
    b.host.start(1)
    t0 = b.host.cycle
    rx = b.drain_rx(0, nrx, limit=limit) if nrx else []
    b.run(len(words) * 400 + 4000)          # every queued word runs to its end
    return b, rx, t0


def seq_bytes(bs):
    return [w_send(x) for x in bs]


# one session: enable, KEY, status, memory access, pointer access with REPEAT, an aborted instruction and a BREAK
KEY_ENABLE = [0xE0] + NVM_KEY
S_STCS = [0xC2, 0x03]                       # STCS ctrl, guard time
S_LDCS = [0x80]                             # LDCS status
S_STS = [0x4C, 0x00, 0x1A, 0x00, 0x00, 0xA5]            # STS a4, i1: 0x00001A00 <- 0xA5
S_LDS = [0x0C, 0x00, 0x1A, 0x00, 0x00]                  # LDS a4, m1
S_STPTR = [0x6B, 0x00, 0x20, 0x00, 0x00]                # ST ptr (4 bytes) = 0x2000
S_REPST = [0xA0, 0x03, 0x64, 0x11, 0x22, 0x33, 0x44]    # REPEAT 3; ST *(ptr++), 1 byte, four times
S_LDPTR = [0x6B, 0x00, 0x20, 0x00, 0x00]
S_REPLD = [0xA0, 0x03, 0x24]                            # REPEAT 3; LD *(ptr++), 1 byte, four times
S_LDS2 = [0x0D, 0x00, 0x20, 0x00, 0x00]                 # LDS a4, m2: reads 0x2000, 0x2001
S_ABORT = [0x0C]                                        # an LDS cut short by a BREAK


def session_words(with_break=True):
    w = [w_idle(16)] + seq_bytes(S_STCS) + seq_bytes(KEY_ENABLE) + seq_bytes(S_LDCS) + [w_recv()]
    w += seq_bytes(S_STS) + seq_bytes(S_LDS) + [w_recv()]
    w += seq_bytes(S_STPTR) + seq_bytes(S_REPST) + seq_bytes(S_LDPTR) + seq_bytes(S_REPLD) + [w_recv()] * 4
    w += seq_bytes(S_LDS2) + [w_recv()] * 2
    if with_break:
        w += seq_bytes(S_ABORT) + [w_break()]
    w += seq_bytes(S_LDCS) + [w_recv()]
    return w


def ok(word, perr=0):
    return word | (par(word) ^ perr) << 8 | 0x600 | perr << 11


SESSION_RX = [ok(0x02), ok(0xA5), ok(0x11), ok(0x22), ok(0x33), ok(0x44), ok(0x11), ok(0x22), ok(0x02)]


def session(src=None, with_break=True):
    t = PdiTarget()
    b, rx, t0 = run_pdi(session_words(with_break), t, len(SESSION_RX), source=src)
    return b, rx, t0, t


def test_session_words_and_model_state():
    b, rx, t0, t = session()
    assert not b.chip.wr_err
    assert rx == SESSION_RX, [hex(x) for x in rx]
    assert not t.errors, t.errors
    assert t.key_ok and t.regs[0] == 0x02 and t.regs[2] == 0x03
    assert [t.mem[0x1A00], [t.mem[0x2000 + i] for i in range(4)]] == [0xA5, [0x11, 0x22, 0x33, 0x44]]
    assert t.ptr == 0x2004 and t.log.count("break") >= 1
    # every host byte of the session arrived exactly once and in order
    exp = S_STCS + KEY_ENABLE + S_LDCS + S_STS + S_LDS + S_STPTR + S_REPST + S_LDPTR + S_REPLD + S_LDS2 + S_ABORT + S_LDCS
    assert t.bytes == exp


def edges(b, net, t0):
    ch = [(c, v) for c, v in b.rec.changes[net] if c >= t0 - 4]
    return [(c1, v1) for (c0, v0), (c1, v1) in zip(ch, ch[1:]) if v1 != v0]


def test_clock_timing_is_exact():
    b, rx, t0, t = session()
    ed = edges(b, "clk", t0)
    rises = [c for c, v in ed if v == 1]
    # inside a frame: low 2 ticks (8 clks), high 2 ticks (8 clks), period 16 clks
    gaps = [y - x for x, y in zip(rises, rises[1:])]
    assert gaps.count(16) > 400, sorted(set(gaps))[:10]
    lows = [c1 - c0 for (c0, v0), (c1, v1) in zip(ed, ed[1:]) if v0 == 0 and v1 == 1]
    assert lows and set(lows) == {8}, sorted(set(lows))


@needs_sigrok
def test_sigrok_avr_pdi_decodes_the_session(tmp_path):
    # no BREAK here: libsigrokdecode's avr_pdi compares the bit value with the string '0' when it ends a BREAK, so it
    # never learns the end of the BREAK and raises on the annotation (checked: the decode stops at the BREAK).
    b, rx, t0, t = session(with_break=False)
    out = sigrok_run(tmp_path, b, ["clk", "data"], "avr_pdi:reset=clk:data=data", "avr_pdi=cmd-data",
                     start=max(0, t0 - 50), real=True, downsample=5)
    got = [x for _, x in out]
    exp = ["STCS ctrl 0x03",
           "KEY 0x" + "".join(f"{x:02x}" for x in reversed(NVM_KEY)),
           "LDCS status 0x02",
           "STS 0x00001a00 0xa5",
           "LDS 0x00001a00 0xa5",
           "ST ptr 0x00002000",
           "REPEAT 0x03",
           "ST *(ptr++) 0x11 0x22 0x33 0x44",
           "ST ptr 0x00002000",
           "REPEAT 0x03",
           "LD *(ptr++) 0x11 0x22 0x33 0x44",
           "LDS 0x00002000 0x2211",
           "LDCS status 0x02"]
    assert got == exp, got


@needs_sigrok
def test_sigrok_frames_have_good_parity_and_stop_bits(tmp_path):
    b, rx, t0, t = session(with_break=False)
    out = sigrok_run(tmp_path, b, ["clk", "data"], "avr_pdi:reset=clk:data=data",
                     "avr_pdi=parity-err:stop-err", start=max(0, t0 - 50), real=True, downsample=5, name="e.vcd")
    assert out == []


def test_target_parity_error_is_flagged_and_stop_bits_returned():
    t = PdiTarget(regs={0: 0x5A}, bad_par={1})
    words = seq_bytes([0x80]) + [w_recv()] + seq_bytes([0x80]) + [w_recv()]
    b, rx, _ = run_pdi(words, t, 2)
    assert rx == [ok(0x5A), ok(0x5A, perr=1)]


def test_default_guard_time_of_128_bits_is_covered_by_the_start_bit_window():
    t = PdiTarget(regs={0: 0x5A})              # CTRL = 0: guard time 128 bits
    b, rx, _ = run_pdi(seq_bytes([0x80]) + [w_recv()], t, 1)
    assert rx == [ok(0x5A)] and t.guard() == 128


def test_no_target_start_bit_gives_0x1000():
    t = PdiTarget()
    b, rx, _ = run_pdi([w_recv()], t, 1)
    assert rx == [0x1000]


def test_every_byte_value_goes_out_with_correct_parity():
    t = PdiTarget()
    vals = [0x00, 0xFF, 0x01, 0x80, 0x55, 0xAA, 0x0F, 0xF0, 0x3C, 0xC3, 0x7E, 0x81]
    words = []
    for i, v in enumerate(vals):
        words += seq_bytes([0x40, 0x10 + i, v])             # STS a1, i1
    b, rx, _ = run_pdi(words, t, 0)
    assert not t.errors, t.errors
    assert [t.mem[0x10 + i] for i in range(len(vals))] == vals


def test_break_is_twelve_low_bits_then_idle():
    t = PdiTarget()
    b, rx, t0 = run_pdi([w_break()], t, 0)
    ed = edges(b, "clk", t0)
    rises = [c for c, v in ed if v == 1]
    ch = [(c, v) for c, v in b.rec.changes["data"] if c >= t0 - 4]
    assert len(rises) == 24, len(rises)
    assert t.log == ["break"]
    # DATA falls 3 ticks before the first clock, and rises after the 12th: 12 bit times of 16 clks plus 12 clks
    assert [v for _, v in ch] == [0, 1] and ch[1][0] - ch[0][0] == 12 * 16 + 12, ch


def test_breaks_are_seen_and_abort_the_instruction():
    t = PdiTarget(mem={0x10: 0x77})
    words = seq_bytes([0x0C, 0x10]) + [w_break()] + seq_bytes([0x0C, 0x10, 0, 0, 0]) + [w_recv()]
    b, rx, _ = run_pdi(words, t, 1)
    assert rx == [ok(0x77)] and t.log.count("break") == 1


# ---------------------------------------------------------------------------------------------- planted faults
FAULTS = {
    "parity bit always 0": ("    mov y, x side 0                 ; even parity\n", "    set y, 0 side 0                 ; even parity\n"),
    "data MSB first": ("    in_shift_right=1 out_shift_right=1", "    in_shift_right=1 out_shift_right=0"),
    "one stop bit only": ("    sbit 1\n    sbit 1\n    jmp top side 1\n", "    sbit 1\n    jmp top side 1\n"),
    "reply sampled before its bit is valid": (
        "    nop side 0 [1]\n    nop side 1\n    nop side 1\n    mov y, pins side 1\n    and y, 1 side 1",
        "    mov y, pins side 0\n    nop side 0\n    nop side 1\n    nop side 1\n    and y, 1 side 1"),
    "start bit not waited for": (".define GUARD 1040", ".define GUARD 1"),
    "BREAK too short": ("    set x, 11 side 1\nbl:", "    set x, 3 side 1\nbl:"),
    "parity error not reported": ("    or y, 2048 side 1               ; parity error\n", "    nop side 1\n"),
    "data not released for the reply": ("    set pindirs, 0 side 1           ; release DATA\n", "    nop side 1\n"),
}


def scenario(src):
    t = PdiTarget(regs={0: 0x02, 2: 0}, mem={0x30: 0x6D, 0x31: 0xB2}, bad_par={2})
    words = (seq_bytes(S_STCS) + seq_bytes([0x80]) + [w_recv()] + seq_bytes([0x0D, 0x30, 0, 0, 0]) + [w_recv()] * 2 +
             seq_bytes(S_ABORT) + [w_break()] + seq_bytes([0x80]) + [w_recv()] + seq_bytes([0xFF, 0x01, 0x80]))
    try:
        b, rx, _ = run_pdi(words, t, 4, source=src, limit=60_000)
    except Exception:
        return False
    exp = [ok(0x02), ok(0x6D), ok(0xB2, perr=1), ok(0x02)]
    return rx == exp and not t.errors and t.regs.get(2) == 3 and t.bytes[:2] == [0xC2, 0x03] \
        and t.bytes[-3:] == [0xFF, 0x01, 0x80] and t.log.count("break") == 1


def test_good_firmware_passes_the_fault_scenario():
    assert scenario(fw_source("pdi_host.pasm"))


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new = FAULTS[name]
    src = fw_source("pdi_host.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    assert not scenario(bad), name
