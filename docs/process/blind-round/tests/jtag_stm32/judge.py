"""Blind round, protocol jtag_stm32: STM32F10xxx JTAG debug port (two TAPs in series). Chip is the debug probe.

Spec: ST RM0008 Rev 20, 31.5 (TAP chain), 31.6.3 (ID code), 31.7 and Table 221 (data registers); ARM IHI 0031D chapter B3
(scan chains, ACK, WAIT). Pins: P0 TCK, P1 TMS, P2 TDI, P3 TDO (from the target). Clock 60 MHz: 16.67 ns.
"""
import random
import tempfile
from bisect import bisect_right
from pathlib import Path

from harness import Fail
from lyrebird.trace import Recorder, sigrok, write_vcd

MAX_CLKS = 6_000_000           # 100 ms
TAIL = 2000
TCK, TMS, TDI, TDO = 0, 1, 2, 3
PULL = {TCK: 0, TMS: 1, TDI: 1}                             # RM0008 31.4.3
TDO_OFF = 0                                                 # JTDO floats outside a shift; the sheet gives it no meaning
T_HIGH = T_LOW = 3             # 50 ns. Limits of this bench: RM0008 has no JTAG timing (see notes.md)
T_CYC = 6                      # 10 MHz
T_SETUP = T_HOLD = 1
T_DOV = 2                      # the target changes TDO this long after the falling edge

IR = {"IDCODE": 0b1110, "DPACC": 0b1010, "APACC": 0b1011}
BS_BYPASS = 0b11111
IDCODE = 0x3BA00477
CTRL, SELECT, RDBUFF = 1, 2, 3                              # A[3:2] of the DP
CSW, TAR, DRW = 0, 1, 3                                     # A[3:2] of the AHB-AP, bank 0
POWER = 0x50000000                                          # CSYSPWRUPREQ, CDBGPWRUPREQ
WORLD = {}                     # memory, WAIT counts and noise, drawn with the transactions


def transactions(rng):
    a, b = rng.sample(range(0x20000000, 0x20005000, 4), 2)
    words = [rng.getrandbits(32) for _ in range(3)]
    WORLD.update(mem={b: words[1]}, waits=[rng.randrange(3) for _ in range(20)], noise=rng.getrandbits(32))
    for i in rng.sample(range(5), 2):
        WORLD["waits"][i] = rng.randrange(1, 4)             # at least two accesses meet a WAIT
    return [
        {"op": "idcode"},
        {"op": "dp_write", "a": CTRL, "value": POWER},
        {"op": "dp_read", "a": CTRL},
        {"op": "dp_write", "a": SELECT, "value": 0},
        {"op": "ap_write", "a": CSW, "value": 0x23000002},
        {"op": "ap_write", "a": TAR, "value": a},
        {"op": "ap_write", "a": DRW, "value": words[0]},
        {"op": "ap_read", "a": DRW},
        {"op": "ap_write", "a": TAR, "value": b},
        {"op": "ap_read", "a": DRW},
        {"op": "ap_write", "a": DRW, "value": words[2]},
        {"op": "ap_read", "a": DRW},
        {"op": "idcode"},
    ]


class Target:
    """Boundary scan TAP (nearest TDI) and Cortex-M3 TAP (nearest TDO). An AP access is busy for a drawn number of
    captures: any number is legal (IHI 0031D, B3.4.3), and a count does not depend on the speed of the probe."""

    def __init__(self):
        self.ir, self.bs = None, None
        self.noise, self.waits = random.Random(WORLD["noise"]), list(WORLD["waits"])
        self.dp, self.ap, self.mem = {CTRL: 0, SELECT: 0}, {CSW: 0, TAR: 0}, dict(WORLD["mem"])
        self.busy, self.result, self.ack = 0, None, None

    def reset(self):
        self.ir, self.bs = IR["IDCODE"], 0b00001            # the DP registers keep their values

    def capture(self, kind):
        if kind == "IR":
            return lsb_first(0b0001, 4) + lsb_first(0b00001, 5)
        head = [0]                                          # an instruction without a register here: bypass
        if self.ir == IR["IDCODE"]:
            head = lsb_first(IDCODE, 32)
        elif self.ir in (IR["DPACC"], IR["APACC"]):
            self.ack = 0b001 if self.busy else 0b010
            value = self.noise.getrandbits(32) if self.busy or self.result is None else self.result
            self.busy = max(self.busy - 1, 0)
            head = lsb_first(self.ack, 3) + lsb_first(value, 32)
        return head + ([0] if self.bs == BS_BYPASS else [self.noise.randrange(2) for _ in range(32)])

    def update(self, kind, reg):
        if kind == "IR":
            self.ir, self.bs = number(reg[:4]), number(reg[4:9])
        elif self.ir in (IR["DPACC"], IR["APACC"]) and self.ack == 0b010 and len(reg) == 36:
            rnw, a, value = reg[0], number(reg[1:3]), number(reg[3:35])
            self.result = self.access(self.ir == IR["APACC"], rnw, a, value)

    def access(self, ap, rnw, a, value):
        if not ap:
            if rnw:
                return {CTRL: self.dp[CTRL] | (self.dp[CTRL] & POWER) << 1, SELECT: self.dp[SELECT], RDBUFF: 0}.get(a)
            self.dp[a] = value
            return None
        self.busy = self.waits.pop(0) if self.waits else 0
        where = self.ap[TAR] & ~3
        if rnw:
            return self.mem.get(where, 0) if a == DRW else self.ap.get(a, 0)
        if a == DRW:
            self.mem[where] = value
        else:
            self.ap[a] = value
        return None


# ---------------------------------------------------------------- TAP

NEXT = {"TLR": ("RTI", "TLR"), "RTI": ("RTI", "SELDR"),
        "SELDR": ("CAPDR", "SELIR"), "CAPDR": ("SHDR", "EX1DR"), "SHDR": ("SHDR", "EX1DR"), "EX1DR": ("PADR", "UPDR"),
        "PADR": ("PADR", "EX2DR"), "EX2DR": ("SHDR", "UPDR"), "UPDR": ("RTI", "SELDR"),
        "SELIR": ("CAPIR", "TLR"), "CAPIR": ("SHIR", "EX1IR"), "SHIR": ("SHIR", "EX1IR"), "EX1IR": ("PAIR", "UPIR"),
        "PAIR": ("PAIR", "EX2IR"), "EX2IR": ("SHIR", "UPIR"), "UPIR": ("RTI", "SELDR")}


def lsb_first(value, n):
    return [value >> i & 1 for i in range(n)]


def number(bits):
    return sum(b << i for i, b in enumerate(bits))


class Tap:
    """TAP controller with the pins of the bench. The device supplies reset, capture and update. ``log`` lists every scan
    as (kind, instruction in force, bits on TDI, bits on TDO, clock of the update). ``visits`` lists the states."""

    def __init__(self, device):
        self.device, self.state, self.tck = device, "SHDR", 0       # powered up in the middle of nowhere
        self.out, self.due = TDO_OFF, []
        self.reg, self.tdi, self.tdo = [0] * 8, [], []
        self.log, self.visits = [], []

    def level(self, b, p):
        return b.pin(p) if b.driven(p) else PULL[p]

    def __call__(self, b, c):
        while self.due and c >= self.due[0][0]:
            self.out = self.due.pop(0)[1]
        tck = self.level(b, TCK)
        if tck and not self.tck:
            self.rise(self.level(b, TMS), self.level(b, TDI), c)
        elif self.tck and not tck:
            self.due.append((c + T_DOV, self.reg[0] if self.state in ("SHDR", "SHIR") else TDO_OFF))
        self.tck = tck
        b.set_in(TDO, self.out)

    def rise(self, tms, tdi, c):
        s = self.state
        if s in ("CAPDR", "CAPIR"):
            self.reg, self.tdi, self.tdo = self.device.capture(s[3:]), [], []
        elif s in ("SHDR", "SHIR"):
            self.tdi.append(tdi)
            self.tdo.append(self.reg[0])
            self.reg = self.reg[1:] + [tdi]
        self.state = NEXT[s][tms]
        self.visits.append((c, self.state))
        if self.state in ("UPDR", "UPIR"):
            self.log.append((self.state[2:], self.device.ir, self.tdi, self.tdo, c))
            self.device.update(self.state[2:], self.reg)
        elif self.state == "TLR":
            self.device.reset()


def attach(bench):
    tap = Tap(Target())
    bench.devices.append(tap)
    for n, p in (("tck", TCK), ("tms", TMS), ("tdi", TDI)):
        bench.add_net(n, lambda b, p=p: b.pin(p))
        bench.add_net("drv_" + n, lambda b, p=p: int(b.driven(p)))
    bench.add_net("drv_tdo", lambda b: int(b.driven(TDO)))
    bench.add_net("tdo", lambda b: tap.out)
    return tap


# ---------------------------------------------------------------- check of the pins

def need(n, least, what, c):
    if n < least:
        raise Fail(f"{what} {n} clocks ({n * 50 / 3:.0f} ns) at clock {c}, minimum {least} clocks")


def check_pins(tap, rec, start):
    for n, p in (("tck", "TCK (P0)"), ("tms", "TMS (P1)"), ("tdi", "TDI (P2)")):
        if not rec.level_at("drv_" + n, start) or any(not v for c, v in rec.changes["drv_" + n] if c >= start):
            raise Fail(f"{p} is not driven from setup on")
    if any(v for _, v in rec.changes["drv_tdo"]):
        raise Fail("the chip drives TDO (P3), which is an output of the target")
    if rec.level_at("tck", start):
        raise Fail("TCK must be low when setup returns")
    before = [s for c, s in tap.visits if c <= start]
    if "TLR" not in before:
        raise Fail("setup did not bring the TAP controller to Test-Logic-Reset")
    if before[-1] != "RTI":
        raise Fail("the TAP controller is not in Run-Test/Idle when setup returns")
    after = [s for c, s in tap.visits if c > start]
    for s, name in (("TLR", "Test-Logic-Reset"), ("PADR", "Pause-DR"), ("PAIR", "Pause-IR")):
        if s in after:
            raise Fail(f"the TAP controller enters {name} after setup")
    if rec.level_at("tck", rec.end) or (after and after[-1] != "RTI"):
        raise Fail("at the end of the run TCK must be low and the TAP controller in Run-Test/Idle")
    edges = [(c, v) for c, v in rec.changes["tck"] if c > start]
    for (a, v), (b, _) in zip(edges, edges[1:]):
        need(b - a, T_HIGH if v else T_LOW, "TCK high" if v else "TCK low", a)
    ups = [c for c, v in edges if v]
    for a, b in zip(ups, ups[1:]):
        need(b - a, T_CYC, "TCK cycle", a)
    for n in ("tms", "tdi"):
        moves = [c for c, _ in rec.changes[n] if c > start]
        for m in moves:
            k = bisect_right(ups, m)                                # ups[k - 1] <= m < ups[k]
            if k:
                need(m - ups[k - 1], T_HOLD, f"{n.upper()} hold time after TCK rises", m)
            if k < len(ups):
                need(ups[k] - m, T_SETUP, f"{n.upper()} set-up time before TCK rises", m)


def decode(rec, start, tmp, name, classes):
    vcd = Path(tmp) / f"{name}.vcd"
    write_vcd(vcd, rec, names=["tck", "tms", "tdi", "tdo"], real=True, start=start)
    return {k: [x for _, x in sigrok(vcd, f"jtag:tck=tck:tms=tms:tdi=tdi:tdo=tdo,{name}", f"{name}={k}")] for k in classes}


# ---------------------------------------------------------------- check of the scans

DP_NAME = {0: "Reserved", CTRL: "DP CTRL/STAT", SELECT: "DP SELECT", RDBUFF: "DP RDBUFF"}


def accesses(t):
    """The register accesses of one transaction, as (instruction, RnW, A[3:2], data or None)."""
    port = {"dp": "DPACC", "ap": "APACC"}[t["op"][:2]]
    if t["op"].endswith("write"):
        return [(port, 0, t["a"], t["value"])]
    return [(port, 1, t["a"], None), ("DPACC", 1, RDBUFF, None)]


def expected_replies(txns):
    """What each read must return, from the transactions and the drawn memory alone."""
    out, dp, ap, mem = {}, {}, {}, dict(WORLD["mem"])
    for i, t in enumerate(txns):
        if t["op"] == "idcode":
            out[i] = IDCODE
        elif t["op"] == "dp_write":
            dp[t["a"]] = t["value"]
        elif t["op"] == "dp_read":
            out[i] = 0xF0000000 if dp[CTRL] == POWER else 0
        elif t["op"] == "ap_write":
            if t["a"] == DRW:
                mem[ap[TAR]] = t["value"]
            else:
                ap[t["a"]] = t["value"]
        else:
            out[i] = mem[ap[TAR]]
    return out


def show(bits):
    return "".join(map(str, bits))


def take(scans, what, name):
    """The next scan pair: IR scan with ``name``, then one DR scan. Returns the DR scan."""
    for kind in ("IR", "DR"):
        if not scans:
            raise Fail(f"{what}: the {kind} scan is missing")
        got, ir, tdi, tdo, c = scans.pop(0)
        if got != kind:
            raise Fail(f"{what}: {got} scan at clock {c}, expected {'an IR' if kind == 'IR' else 'a DR'} scan")
        if kind == "IR":
            want = lsb_first(IR[name], 4) + lsb_first(BS_BYPASS, 5)
            if tdi != want:
                raise Fail(f"{what}: IR scan sent {show(tdi)}, expected {show(want)} (first bit on the left)")
    return tdi, tdo


def check_scans(tap, start, txns):
    """Compares every scan with the transactions. Returns the lines that the decoder must print."""
    scans, lines = [s for s in tap.log if s[4] > start], []
    for i, t in enumerate(txns):
        what = f"txn {i} ({t['op']})"
        if t["op"] == "idcode":
            tdi, _ = take(scans, what, "IDCODE")
            if len(tdi) != 33:
                raise Fail(f"{what}: DR scan of {len(tdi)} bits, expected 33")
            lines += ["IR: IDCODE", f"IDCODE: 0x{IDCODE:x} (ARM Ltd.: JTAG-DP/JTAG-DP)"]
            continue
        for port, rnw, a, value in accesses(t):
            while True:
                tdi, tdo = take(scans, what, port)
                if len(tdi) != 36:
                    raise Fail(f"{what}: {port} DR scan of {len(tdi)} bits, expected 36")
                if tdi[:3] != [rnw] + lsb_first(a, 2) or (value is not None and number(tdi[3:35]) != value):
                    data = "x" * 32 if value is None else show(lsb_first(value, 32))
                    raise Fail(f"{what}: {port} DR scan sent {show(tdi)}, expected {rnw}{show(lsb_first(a, 2))}{data}x"
                               " (first bit on the left)")
                ack = number(tdo[:3])
                reg = DP_NAME[a] if port == "DPACC" else f"{a:02b}"
                lines += [f"IR: {port}",
                          f"New transaction: DATA: 0x{number(tdi[3:35]):x}, A: {reg}, RnW: {'Read' if rnw else 'Write'} request",
                          f"Previous transaction result: DATA: 0x{number(tdo[3:35]):x}, ACK: {'OK/FAULT' if ack == 2 else 'WAIT'}"]
                if ack == 2:
                    break
    if scans:
        raise Fail(f"{len(scans)} scans too many, the first at clock {scans[0][4]}")
    return lines


def check(state, bench, txns, replies, tmp):
    rec, start = bench.rec, bench.setup_done
    check_pins(state, rec, start)
    lines = check_scans(state, start, txns)
    if len(replies) != len(txns):
        raise Fail(f"transact returned {len(replies)} results for {len(txns)} transactions")
    for i, want in expected_replies(txns).items():
        if replies[i] != want:
            raise Fail(f"txn {i} ({txns[i]['op']}): transact returned {replies[i]!r}, expected {want} ({want:08X}h)")
    got = decode(rec, start, tmp, "jtag_stm32", ("command", "warning"))
    if got["command"] != lines or got["warning"]:
        k = next((k for k, (a, b) in enumerate(zip(got["command"], lines)) if a != b), min(len(got["command"]), len(lines)))
        raise Fail(f"the independent decoder read {got['command'][k:k + 1]} as line {k}, expected {lines[k:k + 1]}"
                   f" ({len(got['command'])} lines, expected {len(lines)}; warnings {got['warning']})")


PROTO = ("retry", "swap", "no_bypass", "same_ir", "wrong_a", "skip", "extra", "chain")


def run_fake(p, txns, retry=True, swap=False, no_bypass=False, same_ir=False, wrong_a=False, skip=None, extra=False, chain=1):
    """swap: IR bits of the two TAPs exchanged. same_ir: the IR scan is left out when the instruction does not change.
    chain 0: DR scans without the bit of the other TAP."""
    last, out = [None], []

    def pair(name, bits):
        if not (same_ir and last[0] == name):
            m3, bs = lsb_first(IR[name], 4), lsb_first(0 if no_bypass else BS_BYPASS, 5)
            p.scan("IR", bs + m3 if swap else m3 + bs)
        last[0] = name
        return p.scan("DR", bits + [None] * chain)

    for i, t in enumerate(txns):
        if i == skip:
            out.append(expected_replies(txns).get(i))
            continue
        if t["op"] == "idcode":
            out.append(number(pair("IDCODE", [None] * 32)[:32]))
            continue
        got = None
        for port, rnw, a, value in accesses(t):
            for _ in range(20):
                bits = [rnw] + lsb_first(a ^ int(wrong_a and i == 4), 2)
                got = pair(port, bits + (lsb_first(value, 32) if value is not None else [None] * 32))
                if number(got[:3]) == 2 or not retry:
                    break
        out.append(number(got[3:35]) if t["op"].endswith("read") else None)
    if extra:
        pair("IDCODE", [None] * 32)
    return out


CASES = [
    ("normal waveform, 2 MHz", {}, "accepted"),
    ("legal minimums: TCK high 3, low 3 (10 MHz)", dict(lo=3, hi=3), "accepted"),
    ("legal: straight from Update-DR to Select-DR-Scan, 10 MHz", dict(lo=3, hi=3, direct=True), "accepted"),
    ("legal minimum set-up: TMS and TDI change one clock before the rising edge", dict(late=14, early=0), "accepted"),
    ("legal minimum hold: TMS and TDI change one clock after the rising edge", dict(late=-14), "accepted"),
    ("legal: 9 cycles in Run-Test/Idle between scans", dict(idle=9), "accepted"),
    ("legal: ones in the bits that have no meaning", dict(x=1), "accepted"),
    ("legal: 20 cycles with TMS high in setup", dict(resets=20), "accepted"),
    ("legal: 100 kHz", dict(lo=300, hi=300), "accepted"),
    ("TCK high 2", dict(lo=5, hi=2), "rejected"),
    ("TCK low 2", dict(lo=2, hi=5), "rejected"),
    ("TMS and TDI change with the rising edge", dict(late=15, early=0), "rejected"),
    ("no reset sequence in setup", dict(resets=0), "rejected"),
    ("four cycles with TMS high in setup", dict(resets=4), "rejected"),
    ("back to Test-Logic-Reset during the run", dict(tlr=True), "rejected"),
    ("Pause states used", dict(pause=True), "rejected"),
    ("TDO taken before it is valid", dict(early=14), "rejected"),
    ("one IR bit inverted", dict(flip=(2, 6)), "rejected"),
    ("one data bit inverted", dict(flip=(3, 20)), "rejected"),
    ("RnW inverted", dict(flip=(5, 0)), "rejected"),
    ("one bit missing in a DR scan", dict(short=(3, -1)), "rejected"),
    ("one bit too many in a DR scan", dict(short=(3, 1)), "rejected"),
    ("most significant bit first", dict(msb=True), "rejected"),
    ("IR bits of the two TAPs exchanged", dict(swap=True), "rejected"),
    ("boundary scan TAP not in BYPASS", dict(no_bypass=True), "rejected"),
    ("DR scans without the bypass bit", dict(chain=0), "rejected"),
    ("IR scan left out when the instruction stays the same", dict(same_ir=True), "rejected"),
    ("WAIT ignored", dict(retry=False), "rejected"),
    ("wrong register address", dict(wrong_a=True), "rejected"),
    ("one transaction missing", dict(skip=6), "rejected"),
    ("one scan pair too many", dict(extra=True), "rejected"),
    ("TDI released during the run", dict(off=TDI), "rejected"),
    ("chip drives TDO", dict(tdo_oe=True), "rejected"),
    ("wrong value returned", dict(reply=lambda r: r[:9] + [r[9] ^ 1] + r[10:]), "rejected"),
    ("value returned with ACK bits left in", dict(reply=lambda r: r[:7] + [r[7] << 3 | 2] + r[8:]), "rejected"),
]


def decoder_alone():
    """The decoder on its own, without the scan log, notices one inverted data bit."""
    seen = []
    for kw in ({}, dict(flip=(13, 20))):
        txns = transactions(random.Random(7))
        p = Probe(**kw)
        run_fake(p, txns)
        p.finish()
        with tempfile.TemporaryDirectory() as d:
            seen.append(decode(p.fb.rec, p.fb.setup_done, d, "jtag_stm32", ("command",))["command"])
    diff = [(a, b) for a, b in zip(*seen) if a != b]
    print("decoder alone:", len(seen[0]), "lines, changed by one inverted bit:", diff[:1])
    return bool(diff)


# ---------------------------------------------------------------- selftest

class FakeBench:
    def __init__(self):
        self.rec = Recorder([])
        self.nets, self.devices = {}, []
        self.setup_done, self.cycle = 0, 0
        self.lv, self.oe, self.ext = [0, 1, 1, 0], [False] * 4, 0

    def pin(self, p):
        return self.lv[p] if self.oe[p] else 0

    def driven(self, p):
        return self.oe[p]

    def set_in(self, p, v):
        self.ext = v

    def add_net(self, name, fn):
        self.nets[name] = fn
        self.rec.names.append(name)
        self.rec.changes[name] = []
        self.rec._last[name] = None

    def step(self, tck, tms, tdi, n=1):
        self.lv[:3] = [tck, tms, tdi]
        for _ in range(n):
            for d in self.devices:
                d(self, self.cycle)
            self.rec.log(self.cycle, **{k: f(self) for k, f in self.nets.items()})
            self.cycle += 1


class Probe:
    """An independent controller. lo, hi: clocks of TCK low and high. late: clocks from the falling TCK edge to the change
    of TMS and TDI (negative: before it, while TCK is still high). early: TDO is taken this many clocks before
    TCK rises (0: in the first clock with TCK high)."""

    def __init__(self, lo=15, hi=15, late=0, early=0, idle=1, resets=6, tdo_oe=False, off=None, pause=False, direct=False,
                 x=0, flip=None, short=None, msb=False, tlr=False):
        self.k = dict(locals())
        self.fb = FakeBench()
        self.tap = attach(self.fb)
        self.fb.step(0, 1, 1, 30)
        self.fb.oe = [True, True, True, tdo_oe]
        self.tms, self.tdi, self.scans = 1, 1, 0
        for _ in range(resets):
            self.tick(1, 1)
        self.tick(0, 1)
        self.fb.step(0, self.tms, self.tdi, lo)
        self.fb.setup_done = self.fb.cycle - 1

    def tick(self, tms, tdi, nxt=None):
        """One TCK cycle that starts with TCK low. Returns TDO."""
        k = self.k
        self.fb.step(0, self.tms, self.tdi, max(k["late"], 0))
        self.tms, self.tdi = tms, tdi
        self.fb.step(0, tms, tdi, k["lo"] - max(k["late"], 0) - k["early"])
        seen = self.fb.ext
        self.fb.step(0, tms, tdi, k["early"])
        tail = max(-k["late"], 0)
        self.fb.step(1, tms, tdi)
        if not k["early"]:
            seen = self.fb.ext
        self.fb.step(1, tms, tdi, k["hi"] - tail - 1)
        if tail:
            self.tms, self.tdi = nxt or (tms, tdi)
            self.fb.step(1, self.tms, self.tdi, tail)
        return seen

    def scan(self, kind, bits):
        """From Run-Test/Idle, or from Update when ``direct``, to Update and on."""
        k, n = self.k, self.scans
        self.scans += 1
        if n == 5 and k["off"] is not None:
            self.fb.oe[k["off"]] = False
        bits = [k["x"] if b is None else b for b in bits]
        if k["flip"] and k["flip"][0] == n:
            bits[k["flip"][1]] ^= 1
        if k["short"] and k["short"][0] == n:
            bits = bits[:k["short"][1]] if k["short"][1] < 0 else bits + [0] * k["short"][1]
        if k["msb"]:
            bits = bits[::-1]
        walk = ([(1, 1)] if kind == "IR" else []) + [(1, 1), (0, 1), (0, 1)]
        walk += [(int(i == len(bits) - 1), b) for i, b in enumerate(bits)]
        walk += [(0, 1), (1, 1), (1, 1)] if k["pause"] else [(1, 1)]
        walk += [] if k["direct"] else [(0, 1)] * k["idle"]
        first = (2 if kind == "IR" else 1) + 2
        seen = [self.tick(*w, nxt=(walk + [(1, 1)])[i + 1]) for i, w in enumerate(walk)]
        if n == 3 and k["tlr"]:
            for t in (1, 1, 1, 1, 1, 0):
                self.tick(t, 1)
        return seen[first:first + len(bits)]

    def finish(self):
        if self.k["direct"]:
            self.tick(0, 1)
        self.fb.step(0, self.tms, self.tdi, 500)


def verdict_of(txns, reply=None, **kw):
    probe = Probe(**{k: v for k, v in kw.items() if k not in PROTO})
    replies = run_fake(probe, txns, **{k: v for k, v in kw.items() if k in PROTO})
    probe.finish()
    if reply:
        replies = reply(replies)
    with tempfile.TemporaryDirectory() as d:
        try:
            check(probe.tap, probe.fb, txns, replies, d)
            return "accepted", None
        except Fail as e:
            return "rejected", str(e)


def selftest():
    ok = True
    for name, kw, want in CASES:
        verdict, why = verdict_of(transactions(random.Random(7)), **kw)
        print(f"{name} -> {verdict}" + (f": {why}" if why else "") + ("" if verdict == want else "   <-- UNEXPECTED"))
        ok &= verdict == want
    ok &= decoder_alone()
    if not ok:
        raise SystemExit("selftest: unexpected verdict")
    print("selftest passed")


def seeds(n=20):
    for s in range(n):
        verdict, why = verdict_of(transactions(random.Random(s)))
        if verdict != "accepted":
            raise SystemExit(f"seed {s}: {why}")
    print(f"{n} seeds passed")


if __name__ == "__main__":
    import sys
    seeds() if "--seeds" in sys.argv else selftest()
