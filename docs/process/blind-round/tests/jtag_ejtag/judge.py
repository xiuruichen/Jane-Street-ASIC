"""Blind round, protocol jtag_ejtag: MIPS EJTAG test access port, processor accesses to the probe's memory. Chip is the probe.

Spec: MIPS EJTAG Specification rev. 6.10 (MD00047): TAP 4.2 to 4.4, registers 4.5, processor accesses 4.6.4, timing Table
11.6. Pins: P0 TCK, P1 TMS, P2 TDI, P3 TDO (from the target). Clock 60 MHz: 16.67 ns.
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
PULL = {TCK: 0, TMS: 1, TDI: 1}
TDO_OFF = 1                                                 # 11.6.3: pull-up on TDO
T_HIGH = T_LOW = 1             # Table 11.6: 10 ns each
T_CYC = 2                      # 25 ns
T_SETUP = T_HOLD = 1           # 5 ns and 3 ns
T_DOV = 1                      # 5 ns after the falling edge

IR = {"IDCODE": 0x01, "IMPCODE": 0x03, "ADDRESS": 0x08, "DATA": 0x09, "CONTROL": 0x0A}
NAMES = {v: k for k, v in IR.items()}
ROCC, PRNW, PRACC, PROBEN, PROBTRAP, BRK, DM = 1 << 31, 1 << 19, 1 << 18, 1 << 15, 1 << 14, 1 << 12, 1 << 3
PSZ_WORD = 2 << 29
POLL = ROCC | PRACC | PROBEN | PROBTRAP                     # 8004C000h: changes nothing
FINISH = ROCC | PROBEN | PROBTRAP                           # 8000C000h: PrAcc written 0
IMPCODE = 0x41404000                                        # version 2.6 family, no DMA, 32-bit processor
NOT_PRACC = ~PRACC & 0xFFFFFFFF                              # see transactions
WORLD = {}                     # what the processor does, drawn with the transactions


def transactions(rng):
    """One reset acknowledge, one debug interrupt, then processor accesses: two fetches, then loads and stores, and a last look at CONTROL.

    sigrok jtag_ejtag 0.5.3 looks at a CONTROL scan only when the next CONTROL scan ends, and takes a DATA scan that comes just
    before a CONTROL scan for one. So the run ends with one more CONTROL scan, and bit 18 (PrAcc) of what the target sends in a
    DATA scan is always 0."""
    kinds = [0, 0] + rng.sample([0, 1, 1, 0, 1], 5)
    accesses = []
    for i, store in enumerate(kinds):
        address = 0xFF200200 + 4 * i if i < 2 else rng.randrange(0xFF200000, 0xFF200200, 4)
        accesses.append((store, address, rng.getrandbits(32) & NOT_PRACC if store else None))
    waits = [rng.randrange(3) for _ in kinds]
    for i in rng.sample(range(len(kinds)), 2):
        waits[i] = rng.randrange(1, 4)                      # at least two accesses have to be polled for
    WORLD.update(accesses=accesses, waits=waits, noise=rng.getrandbits(32),
                 idcode=rng.getrandbits(20) << 12 | 0x127 << 1 | 1)
    return [
        {"op": "idcode"},
        {"op": "impcode"},
        {"op": "control", "value": PRACC | PROBEN | PROBTRAP},          # Rocc written 0: reset acknowledged
        {"op": "control", "value": POLL | BRK},                         # debug interrupt
        *({"op": "serve", "data": rng.getrandbits(32)} for _ in kinds),
        {"op": "control", "value": POLL},
    ]


class Target:
    """TAP with a five-bit instruction register and a 32-bit processor that has just been reset. An access becomes pending
    after a drawn number of polls: the processor is not synchronous to TCK, so any number is legal."""

    def __init__(self):
        self.ir = None
        self.noise = random.Random(WORLD["noise"])
        self.todo, self.waits = list(WORLD["accesses"]), list(WORLD["waits"])
        self.rocc, self.enable, self.dm = 1, 0, 0
        self.pending, self.wait = None, 0
        self.data, self.loads = 0, []

    def reset(self):
        self.ir = IR["IDCODE"]

    def start_next(self):
        self.wait = self.waits.pop(0) if self.todo else 0

    def poll(self):
        if self.dm and self.pending is None and self.todo:
            if self.wait:
                self.wait -= 1
            else:
                self.pending = self.todo.pop(0)

    def control(self):
        v = self.rocc << 31 | self.enable | self.dm * DM
        if self.pending:
            return v | PSZ_WORD | PRACC | self.pending[0] * PRNW
        return v | self.noise.getrandbits(2) << 29 | self.noise.getrandbits(1) * PRNW     # undefined

    def capture(self, kind):
        if kind == "IR":
            return lsb_first(0b00001, 5)
        name = NAMES.get(self.ir)
        if name == "CONTROL":
            self.poll()
            return lsb_first(self.control(), 32)
        if name in ("IDCODE", "IMPCODE"):
            return lsb_first(WORLD["idcode"] if name == "IDCODE" else IMPCODE, 32)
        if name == "ADDRESS":
            return lsb_first(self.pending[1] if self.pending else self.noise.getrandbits(32), 32)
        if name == "DATA":
            store = self.pending and self.pending[0]
            return lsb_first(self.pending[2] if store else self.noise.getrandbits(32) & NOT_PRACC, 32)
        return [0]

    def update(self, kind, reg):
        if kind == "IR":
            self.ir = number(reg)
            return
        name = NAMES.get(self.ir)
        if name == "DATA":
            self.data = number(reg)
        elif name == "CONTROL" and len(reg) == 32:
            v = number(reg)
            if self.rocc and v & ROCC:
                return                                      # no write until the reset is acknowledged
            self.rocc, self.enable = 0, v & (PROBEN | PROBTRAP)
            if v & BRK and not self.dm:
                self.dm = 1
                self.start_next()
            if not v & PRACC and self.pending:
                if not self.pending[0]:
                    self.loads.append((self.pending[1], self.data))
                self.pending = None
                self.start_next()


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

def expected_replies(txns):
    """What transact must return, from the drawn accesses alone."""
    out, todo = [], list(WORLD["accesses"])
    for t in txns:
        if t["op"] == "serve":
            store, address, data = todo.pop(0)
            out.append([1, address, data] if store else [0, address])
        else:
            out.append({"idcode": WORLD["idcode"], "impcode": IMPCODE}.get(t["op"]))
    return out


def same(a, b):
    return list(a) == b if isinstance(a, (list, tuple)) and isinstance(b, list) else a == b


def show(v):
    return "[" + ", ".join(map(show, v)) + "]" if isinstance(v, (list, tuple)) else f"{v:X}h" if isinstance(v, int) else repr(v)


def check_scans(tap, start, txns, replies):
    """Compares every scan with the transactions. IR scans only select: what counts is the instruction of each DR scan."""
    scans, accesses = [], list(WORLD["accesses"])
    for kind, ir, tdi, tdo, c in tap.log:
        if c <= start:
            continue
        if kind == "IR":
            if len(tdi) != 5:
                raise Fail(f"IR scan of {len(tdi)} bits at clock {c}, expected 5")
            if number(tdi) not in NAMES:
                raise Fail(f"IR scan at clock {c} selects instruction {number(tdi):02X}h, which no transaction uses")
        else:
            scans.append((NAMES.get(ir, f"{ir:02X}h"), tdi, tdo, c))

    def take(what, name, value=None):
        if not scans:
            raise Fail(f"{what}: the {name} scan is missing")
        got, tdi, tdo, c = scans.pop(0)
        if got != name:
            raise Fail(f"{what}: DR scan of {got} at clock {c}, expected {name}")
        if len(tdi) != 32:
            raise Fail(f"{what}: {name} scan of {len(tdi)} bits, expected 32")
        if value is not None and number(tdi) != value:
            raise Fail(f"{what}: {name} scan at clock {c} wrote {number(tdi):08X}h, expected {value:08X}h")
        return number(tdo)

    for i, (t, r) in enumerate(zip(txns, replies)):
        what = f"txn {i} ({t['op']})"
        if t["op"] == "serve":
            store, _, _ = accesses.pop(0)
            while not take(what + ", polling", "CONTROL", POLL) & PRACC:
                pass
            take(what, "ADDRESS")
            take(what, "DATA", None if store else t["data"])
            take(what + ", finishing", "CONTROL", FINISH)
        elif t["op"] == "control":
            seen = take(what, "CONTROL", t["value"])
            if r != seen:
                raise Fail(f"{what}: transact returned {show(r)}, but the target sent {show(seen)}")
        else:
            take(what, t["op"].upper())
    if scans:
        raise Fail(f"{len(scans)} DR scans too many, the first is {scans[0][0]} at clock {scans[0][3]}")


def expected_lines(txns):
    lines, todo = [], list(WORLD["accesses"])
    for t in txns:
        if t["op"] == "serve":
            store, address, data = todo.pop(0)
            lines.append(f"PrAcc: {'Store' if store else 'Load/Fetch'}, A: 0x{address:08X}, D: 0x{data if store else t['data']:08X}")
    return lines


def check(state, bench, txns, replies, tmp):
    rec, start = bench.rec, bench.setup_done
    check_pins(state, rec, start)
    if len(replies) != len(txns):
        raise Fail(f"transact returned {len(replies)} results for {len(txns)} transactions")
    check_scans(state, start, txns, replies)
    for i, want in enumerate(expected_replies(txns)):
        if want is not None and not same(replies[i], want):
            raise Fail(f"txn {i} ({txns[i]['op']}): transact returned {show(replies[i])}, expected {show(want)}")
    loads = [(a, t["data"]) for (s, a, _), t in zip(WORLD["accesses"], txns[4:]) if not s]
    if state.device.loads != loads or state.device.pending or state.device.todo:
        raise Fail("the processor did not get the data of every load")
    got, want = decode(rec, start, tmp, "jtag_ejtag", ("pracc",))["pracc"], expected_lines(txns)
    if got != want:
        raise Fail(f"the independent decoder read {got}, expected {want}")


PROTO = ("same_ir", "nopoll", "nofinish", "rocc", "no_ack", "order", "skip", "extra", "read_only", "ir_len")


def run_fake(p, txns, same_ir=True, nopoll=False, nofinish=None, rocc=False, no_ack=False, order=False, skip=None, extra=False,
             read_only=False, ir_len=5):
    """same_ir: no IR scan when the instruction stays the same. nopoll: one look at CONTROL only. order: DATA before
    ADDRESS. rocc: PrAcc is cleared with Rocc written 0. read_only: the data of a load is never written."""
    last, out = [None], []

    def reg(name, value=None):
        if not (same_ir and last[0] == name):
            p.scan("IR", lsb_first(IR[name], ir_len))
        last[0] = name
        return number(p.scan("DR", [None] * 32 if value is None else lsb_first(value, 32)))

    for i, t in enumerate(txns):
        if i == skip:
            out.append(expected_replies(txns)[i])
        elif t["op"] == "control":
            out.append(reg("CONTROL", t["value"] | (ROCC if no_ack else 0)))
        elif t["op"] != "serve":
            out.append(reg(t["op"].upper()))
        else:
            for _ in range(20):
                ctrl = reg("CONTROL", POLL)
                if ctrl & PRACC or nopoll:
                    break
            store = ctrl >> 19 & 1
            if order:
                data = reg("DATA", None if store else t["data"])
            address = reg("ADDRESS")
            if not order:
                data = reg("DATA", None if store or read_only else t["data"])
            if i != nofinish:
                reg("CONTROL", FINISH ^ (ROCC if rocc else 0))
            out.append([1, address, data] if store else [0, address])
    if extra:
        reg("CONTROL", POLL)
    return out


CASES = [
    ("normal waveform, 2 MHz", {}, "accepted"),
    ("legal minimum: TCK high 1, low 1 (30 MHz)", dict(lo=1, hi=1), "accepted"),
    ("legal: straight from Update to Select-DR-Scan, 30 MHz", dict(lo=1, hi=1, direct=True), "accepted"),
    ("legal: an IR scan before every DR scan", dict(same_ir=False), "accepted"),
    ("legal minimum set-up: TMS and TDI change one clock before the rising edge", dict(late=14), "accepted"),
    ("legal minimum hold: TMS and TDI change one clock after the rising edge", dict(late=-14), "accepted"),
    ("legal: 9 cycles in Run-Test/Idle between scans", dict(idle=9), "accepted"),
    ("legal: ones in the bits that have no meaning", dict(x=1), "accepted"),
    ("legal: 100 kHz", dict(lo=300, hi=300), "accepted"),
    ("TMS and TDI change with the rising edge", dict(late=15), "rejected"),
    ("no reset sequence in setup", dict(resets=0), "rejected"),
    ("four cycles with TMS high in setup", dict(resets=4), "rejected"),
    ("back to Test-Logic-Reset during the run", dict(tlr=True), "rejected"),
    ("Pause states used", dict(pause=True), "rejected"),
    ("TDO taken before it is valid", dict(early=14), "rejected"),
    ("one IR bit inverted", dict(flip=(2, 1)), "rejected"),
    ("one bit of a control write inverted", dict(flip=(5, 14)), "rejected"),
    ("one bit missing in a DR scan", dict(short=(5, -1)), "rejected"),
    ("one bit too many in a DR scan", dict(short=(5, 1)), "rejected"),
    ("four-bit IR scan", dict(ir_len=4), "rejected"),
    ("most significant bit first", dict(msb=True), "rejected"),
    ("reset not acknowledged", dict(no_ack=True), "rejected"),
    ("CONTROL looked at once only", dict(nopoll=True), "rejected"),
    ("one access not finished", dict(nofinish=6), "rejected"),
    ("Rocc written 0 when finishing", dict(rocc=True), "rejected"),
    ("DATA before ADDRESS", dict(order=True), "rejected"),
    ("data of the loads not written", dict(read_only=True), "rejected"),
    ("one transaction missing", dict(skip=6), "rejected"),
    ("one DR scan too many", dict(extra=True), "rejected"),
    ("TDI released during the run", dict(off=TDI), "rejected"),
    ("chip drives TDO", dict(tdo_oe=True), "rejected"),
    ("wrong address returned", dict(reply=lambda r: r[:7] + [[r[7][0], r[7][1] ^ 4, *r[7][2:]]] + r[8:]), "rejected"),
    ("wrong IDCODE returned", dict(reply=lambda r: [r[0] >> 1] + r[1:]), "rejected"),
    ("wrong CONTROL value returned", dict(reply=lambda r: r[:2] + [r[2] ^ ROCC] + r[3:]), "rejected"),
]


def decoder_alone():
    """The decoder on its own, without the scan log, notices one inverted data bit of a load."""
    seen = []
    for at in (None, 20):
        txns = transactions(random.Random(7))
        p = Probe()
        if at is not None:
            txns[4]["data"] ^= 1 << at
        run_fake(p, txns)
        p.finish()
        with tempfile.TemporaryDirectory() as d:
            seen.append(decode(p.fb.rec, p.fb.setup_done, d, "jtag_ejtag", ("pracc",))["pracc"])
    diff = [(a, b) for a, b in zip(*seen) if a != b]
    print("decoder alone:", len(seen[0]), "lines, changed by one inverted bit:", diff)
    return len(diff) == 1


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
