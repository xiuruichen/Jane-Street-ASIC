"""Blind round, protocol ds2408: Maxim DS2408 1-Wire 8-channel addressable switch. Chip is the bus master.

Spec: Maxim DS2408 datasheet, 39 pages: AC table p. 2-3 (standard speed, the rows that hold for any pull-up voltage),
register map p. 8, control function commands p. 13-18, reset p. 24. Pin: P0 OWR, the 1-Wire bus, open drain, pulled up by the bench.
Clock 60 MHz: 1 us = 60 clocks, 1 ms = 60000 clocks.
"""
import random
import tempfile
from bisect import bisect_right
from pathlib import Path

from harness import Fail
from lyrebird.trace import Recorder, sigrok, write_vcd

US, MS = 60, 60_000
MAX_CLKS = 6_000_000           # 100 ms: 224 slots and five resets (see notes.md)
TAIL = 10_000
OWR = 0
DECODER = "onewire_link:owr=owr,onewire_network,ds2408"
ANN = "ds2408=text"
DOWN = 20                      # 20 ns per sample for the sigrok readback
LEAD = 200_000                 # clocks of idle high before the first slot (3.3 ms): the decoder syncs on it
PIO_LOGIC = 0x0088             # PIO logic state register; 0089h is the output latch state (p. 8)
EXT = 0xC3                     # external level of the eight PIO pins, set by the bench

# judge limits, in clocks (p. 2-3)
RST_MIN, RST_MAX = 660 * US, 720 * US      # tRSTL
PDH_MIN, PDH_MAX = 15 * US, 60 * US        # presence start after reset release, judge needs under 60 us
PDL_MIN, PDL_MAX = 60 * US, 280 * US       # tPDL
RSTH_MIN = 480 * US                        # judge needs strictly more than 480 us after reset release
LOW1_MIN, LOW1_MAX = 5 * US, 15 * US       # tW1L, tRL (judge needs strictly less than 15 us)
LOW0_MIN, LOW0_MAX = 60 * US, 120 * US     # tW0L (judge needs strictly less than 120 us)
SLOT_MIN = 65 * US                         # tSLOT
REC_MIN = 5 * US                           # tREC
RDV = 15 * US                              # tMSR maximum: the master samples by here

CHIP = dict(rst=690 * US, rstwait=500 * US, w1=7 * US, w0=65 * US, rd=7 * US, slot=75 * US)
DEV_PDELAY, DEV_PLEN = 30 * US, 120 * US
DEV_RD_START, DEV_RD_END = 30, 16 * US     # a 0 is held for tSPD, 15 to 60 us: the shortest legal part


def wbyte():
    v = 0
    for i in range(8):
        v |= (yield "W") << i
    return v


def wword():
    lo = yield from wbyte()
    hi = yield from wbyte()
    return lo | (hi << 8)


def rbytes(bs):
    for b in bs:
        for i in range(8):
            yield ("R", (b >> i) & 1)


class DevState:
    def __init__(self):
        self.latch = 0xFF          # output latch, all channels off (high) after power-up
        self.ext = EXT


def logic(st):
    """Pin levels: an open-drain pin with latch 0 is pulled low, with latch 1 it follows the external level."""
    return st.latch & st.ext


def device_proto(st):
    if (yield from wbyte()) != 0xCC:          # Skip ROM is the only ROM command the judge asks for
        return
    cmd = yield from wbyte()
    if cmd == 0xF0:                           # Read PIO registers (p. 16): TA1 TA2, then registers from TA on
        a = yield from wword()
        regs = {0x88: logic(st), 0x89: st.latch}        # the only registers the judge reads
        while a in regs:
            yield from rbytes([regs[a]])
            a += 1
    elif cmd == 0x5A:                         # Channel access write (p. 17-18): data, inverse data
        v = yield from wbyte()
        nv = yield from wbyte()
        if nv == v ^ 0xFF:
            st.latch = v
            yield from rbytes([0xAA, logic(st)])        # confirmation, then the pin status
    while True:                               # nothing more modelled, or a failed write (FFh until reset, p. 33)
        yield ("R", 1)


class Slave:
    """1-Wire device on the bus. Sees the chip's pull-down (cl) and drives the wire low (dl) while it sends a 0."""

    def __init__(self, st, pdelay=DEV_PDELAY, plen=DEV_PLEN, present=True):
        self.st, self.pdelay, self.plen, self.present = st, pdelay, plen, present
        self.gen = None
        self.req = None
        self.fall = None
        self.prev = 0
        self.pres = None
        self.drv = None

    def __call__(self, b, c):
        cl = 1 if (b.driven(OWR) and b.pin(OWR) == 0) else 0
        dl = ((self.pres is not None and self.pres[0] <= c < self.pres[1])
              or (self.drv is not None and self.drv[0] <= c < self.drv[1]))
        b.set_in(OWR, 0 if (cl or dl) else 1)
        if cl and not self.prev:
            self._fall(c)
        elif self.prev and not cl:
            self._release(c)
        self.prev = cl

    def _advance(self, val):
        try:
            self.req = self.gen.send(val)
        except StopIteration:
            self.req = "IDLE"

    def _fall(self, c):
        self.fall = c
        if self.gen is None:
            return
        r = self.req
        if isinstance(r, tuple) and r[0] == "R" and r[1] == 0:
            self.drv = (c + DEV_RD_START, c + DEV_RD_END)

    def _release(self, c):
        L = c - self.fall
        if L >= RST_MIN:
            self.gen = device_proto(self.st)
            self.drv = None
            self.pres = (c + self.pdelay, c + self.pdelay + self.plen) if self.present else None
            self._advance(None)
            return
        r = self.req
        if self.gen is None or r == "IDLE":
            return
        if r == "W":
            self._advance(1 if L < LOW1_MAX else 0)
        elif isinstance(r, tuple) and r[0] == "R":
            self._advance(None)


# ---------------------------------------------------------------- transactions

def transactions(rng):
    v1 = rng.randrange(256)
    v2 = (v1 + rng.randrange(1, 256)) % 256
    return [
        {"op": "read_pio", "address": PIO_LOGIC, "length": 2},
        {"op": "channel_write", "value": v1},
        {"op": "read_pio", "address": PIO_LOGIC, "length": 2},
        {"op": "channel_write", "value": v2},
        {"op": "read_pio", "address": PIO_LOGIC, "length": 2},
    ]


def script_for(t):
    """Chip side of one transaction: ("wr", byte) = 8 write slots, ("rd", n) = n read bytes."""
    op = t["op"]
    if op == "read_pio":
        a = t["address"]
        return [("wr", 0xCC), ("wr", 0xF0), ("wr", a & 0xFF), ("wr", a >> 8), ("rd", t["length"])]
    if op == "channel_write":
        v = t["value"]
        return [("wr", 0xCC), ("wr", 0x5A), ("wr", v), ("wr", v ^ 0xFF), ("rd", 1)]
    raise ValueError(op)


def make_plan(txns):
    """Expected bus sequence with a correct device. Items: (kind, value, txn), kind in reset, W, R."""
    st = DevState()
    items, want = [], {}
    for i, t in enumerate(txns):
        items.append(("reset", 0, i))
        gen = device_proto(st)
        state = {"req": gen.send(None)}

        def step(val):
            state["req"] = gen.send(val)

        groups = []
        for kind, v in script_for(t):
            if kind == "wr":
                for k in range(8):
                    bit = (v >> k) & 1
                    if state["req"] != "W":
                        raise RuntimeError("judge script: device did not ask for a write bit")
                    items.append(("W", bit, i))
                    step(bit)
            else:
                g = []
                for _ in range(v):
                    byte = 0
                    for k in range(8):
                        req = state["req"]
                        if not (isinstance(req, tuple) and req[0] == "R"):
                            raise RuntimeError("judge script: device did not send a read bit")
                        items.append(("R", req[1], i))
                        byte |= req[1] << k
                        step(None)
                    g.append(byte)
                groups.append(g)
        op = t["op"]
        if op == "read_pio":
            want[i] = groups[0]
        else:
            assert groups[0] == [0xAA]
            want[i] = 0xAA
    return items, want


def expected_lines(txns, want):
    out = []
    for i, t in enumerate(txns):
        out.append("Reset/presence: true")
        if t["op"] == "read_pio":
            out += ["Read PIO Registers (0xf0)", "Target address: 0x%04x" % t["address"]]
            out += ["Data: 0x%02x" % b for b in want[i]]
        else:
            v = t["value"]
            out += ["Channel Access Write (0x5a)",
                    "Data: 0x%02x (bit-inversion correct: 0x%02x)" % (v, v ^ 0xFF), "Success"]
    return out


# ---------------------------------------------------------------- bench nets and waveform

def add_nets(bench):
    bench.add_net("owr", lambda b: (b.ext_uio >> OWR) & 1)
    bench.add_net("clow", lambda b: int(b.driven(OWR) and b.pin(OWR) == 0))
    bench.add_net("hi", lambda b: int(b.driven(OWR) and b.pin(OWR) == 1))
    bench.add_net("dlow", lambda b: int(((b.ext_uio >> OWR) & 1) == 0
                                        and not (b.driven(OWR) and b.pin(OWR) == 0)))


def attach(bench):
    dev = Slave(DevState())
    add_nets(bench)
    bench.devices.append(dev)
    return dev


def waveform(plan, chip=CHIP):
    lows, t = [], LEAD
    for kind, v, _ in plan:
        if kind == "reset":
            lows.append((t, t + chip["rst"]))
            t += chip["rst"] + chip["rstwait"]
        else:
            L = chip["rd"] if kind == "R" else (chip["w1"] if v == 1 else chip["w0"])
            lows.append((t, t + L))
            t += chip["slot"]
    return lows


class FakeBench:
    """Scripted chip and bus for the selftest and seed runs. Same recorder interface as harness.Bench."""

    def __init__(self, lows, highs=()):
        self.rec = Recorder([])
        self.nets = {}
        self.devices = []
        self.setup_done = LEAD
        self.cycle = 0
        self.ext_uio = 0
        self.lows = sorted(lows)
        self.highs = sorted(highs)
        self._ls = [a for a, _ in self.lows]
        self._hs = [a for a, _ in self.highs]

    @staticmethod
    def _inside(spans_, starts, c):
        i = bisect_right(starts, c) - 1
        return i >= 0 and c < spans_[i][1]

    def driven(self, p):
        return p == OWR and (self._inside(self.lows, self._ls, self.cycle)
                             or self._inside(self.highs, self._hs, self.cycle))

    def pin(self, p):
        return 1 if (p == OWR and self._inside(self.highs, self._hs, self.cycle)) else 0

    def set_in(self, p, v):
        self.ext_uio = (self.ext_uio & ~(1 << p)) | ((v & 1) << p)

    def add_net(self, name, fn):
        self.nets[name] = fn
        self.rec.names.append(name)
        self.rec.changes[name] = []
        self.rec._last[name] = None


def run_fake(txns, chip=CHIP, dev_kw=None, highs=(), drop_last_low=False):
    plan, want = make_plan(txns)
    lows = waveform(plan, chip)
    if drop_last_low:
        lows = lows[:-1]
    fb = FakeBench(lows, highs)
    add_nets(fb)
    fb.devices.append(Slave(DevState(), **(dev_kw or {})))
    horizon = (lows[-1][1] if lows else 0) + TAIL
    for c in range(horizon):
        fb.cycle = c
        for d in fb.devices:
            d(fb, c)
        fb.rec.log(c, **{n: f(fb) for n, f in fb.nets.items()})
    return fb, want


# ---------------------------------------------------------------- judge

def spans(rec, name, start):
    out, on = [], None
    if rec.level_at(name, start):
        on = start
    for c, v in rec.changes[name]:
        if c <= start:
            continue
        if v and on is None:
            on = c
        elif not v and on is not None:
            out.append((on, c))
            on = None
    if on is not None:
        out.append((on, rec.end))
    return out


def check(state, bench, txns, replies, tmp):
    rec, start = bench.rec, bench.setup_done
    plan, want = make_plan(txns)
    if spans(rec, "hi", start):
        raise Fail("chip drove the bus high (push-pull): 1-Wire is open drain, release the pin to send a 1")
    lows = spans(rec, "clow", start)
    dl = spans(rec, "dlow", start)
    chips = []
    for a, b in lows:
        L = b - a
        if L >= RST_MIN:
            if L > RST_MAX:
                raise Fail(f"reset low {L / US:.1f} us at clock {a}, allowed 660 to 720 us (tRSTL)")
            chips.append(("RST", a, b))
        elif LOW1_MIN <= L < LOW1_MAX:
            chips.append(("LOW1", a, b))
        elif LOW0_MIN <= L < LOW0_MAX:
            chips.append(("LOW0", a, b))
        else:
            raise Fail(f"master low {L / US:.1f} us at clock {a}: allowed 5 to under 15 us (write 1, read slot), "
                       f"60 to under 120 us (write 0), or 660 to 720 us (reset)")
    j, prev = 0, None
    for kind, v, i in plan:
        if j >= len(chips):
            raise Fail(f"chip sent {len(chips)} low pulses, expected more (txn {i} {kind})")
        cls, a, b = chips[j]
        j += 1
        if prev is not None:
            pc, pa, pb = prev
            if a - pa < SLOT_MIN:
                raise Fail(f"txn {i}: low at clock {a} only {(a - pa) / US:.1f} us after the previous one, "
                           f"minimum 65 us (tSLOT)")
            if pc == "RST":
                if a - pb <= RSTH_MIN:
                    raise Fail(f"txn {i}: released {(a - pb) / US:.1f} us before the next low, need more than "
                               f"480 us after reset release (tRSTH)")
            elif a - pb < REC_MIN:
                raise Fail(f"txn {i}: released {(a - pb) / US:.1f} us before the next low, need 5 us (tREC)")
        if kind == "reset":
            if cls != "RST":
                raise Fail(f"txn {i}: expected a reset at clock {a}, chip sent a {cls} low")
        else:
            if cls == "RST":
                raise Fail(f"txn {i}: chip sent a reset where a {kind} slot was expected at clock {a}")
            if kind == "W":
                if (cls == "LOW1") != (v == 1):
                    raise Fail(f"txn {i}: write bit {v} at clock {a} has low {(b - a) / US:.1f} us")
                if any(a <= s < a + SLOT_MIN for s, _ in dl):
                    raise Fail(f"txn {i}: device pulled the bus low during a write slot at clock {a}")
            else:
                if cls != "LOW1":
                    raise Fail(f"txn {i}: read slot at clock {a} has low {(b - a) / US:.1f} us, allowed 5 to under 15")
                starts = [s for s, _ in dl if a <= s < a + SLOT_MIN]
                if v == 0 and not any(s <= a + RDV for s in starts):
                    raise Fail(f"txn {i}: read bit 0 expected, no device pull-down within 15 us after the "
                               f"master low at clock {a} (tRDV)")
                if v == 1 and starts:
                    raise Fail(f"txn {i}: read bit 1 expected, device pulled the bus low at clock {starts[0]}")
        if cls == "RST":
            after = [(s, e) for s, e in dl if s > b]
            if not after or after[0][0] - b >= PDH_MAX:
                raise Fail(f"txn {i}: no presence pulse within 60 us after the reset release at clock {b}")
            s, e = after[0]
            if not (PDH_MIN <= s - b):
                raise Fail(f"txn {i}: presence starts {(s - b) / US:.1f} us after reset release, "
                           f"allowed 15 to under 60 us (tPDH)")
            if not (PDL_MIN <= e - s <= PDL_MAX):
                raise Fail(f"txn {i}: presence low {(e - s) / US:.1f} us, allowed 60 to 280 us (tPDL)")
        prev = (cls, a, b)
    if j != len(chips):
        raise Fail(f"chip sent {len(chips)} low pulses, expected {j}")
    if len(replies) != len(txns):
        raise Fail(f"transact returned {len(replies)} results for {len(txns)} transactions")
    for i, v in want.items():
        got = replies[i]
        if isinstance(got, (list, tuple)):
            got = list(got)
        if got != v:
            raise Fail(f"txn {i}: transact returned {got}, expected {v}")
    vcd = Path(tmp) / "owr.vcd"
    write_vcd(vcd, rec, names=["owr"], real=True, start=max(0, start - LEAD))
    got = [t for _, t in sigrok(vcd, DECODER, ANN, downsample=DOWN)]
    exp = expected_lines(txns, want)
    if got != exp:
        k = next((n for n in range(min(len(got), len(exp))) if got[n] != exp[n]), min(len(got), len(exp)))
        g = got[k] if k < len(got) else "<nothing>"
        e = exp[k] if k < len(exp) else "<nothing>"
        raise Fail(f"sigrok ds2408 read line {k}: {g!r}, expected {e!r}")


# ---------------------------------------------------------------- selftest and seeds

SEL_R = [{"op": "read_pio", "address": PIO_LOGIC, "length": 2}]
SEL_W = [{"op": "channel_write", "value": 0x3C}, {"op": "read_pio", "address": PIO_LOGIC, "length": 2}]


def _verdict(txns, **kw):
    fb, want = run_fake(txns, **{k: v for k, v in kw.items() if k != "mutate"})
    replies = [want.get(i) for i in range(len(txns))]
    if kw.get("mutate") == "reply":
        r = replies[0]
        replies[0] = (r ^ 1) if isinstance(r, int) else [r[0] ^ 1] + r[1:]
    with tempfile.TemporaryDirectory() as d:
        try:
            check(None, fb, txns, replies, Path(d))
            return "accepted", None
        except Fail as e:
            return "rejected", str(e)


def selftest():
    full = transactions(random.Random(1))
    assert len(full) >= 3 and len({repr(t) for t in full}) >= 3
    short = dict(CHIP)
    ext_lo = dict(rst=660 * US, rstwait=481 * US, w1=5 * US, w0=60 * US, rd=5 * US, slot=65 * US)
    ext_hi = dict(rst=720 * US, rstwait=500 * US, w1=14 * US, w0=119 * US, rd=14 * US, slot=125 * US)
    cases = [
        ("spec waveform: five transactions with random channel data", full, {}, "accepted"),
        ("legal minimums: reset 660 us, rstwait 481 us, write 1 low 5 us, write 0 low 60 us, slot 65 us, "
         "presence at 15 us lasting 60 us", SEL_W,
         dict(chip=ext_lo, dev_kw=dict(pdelay=15 * US, plen=60 * US)), "accepted"),
        ("legal maximums: reset 720 us, write 0 low 119 us, read low 14 us, presence at 59 us lasting 280 us",
         SEL_W, dict(chip=ext_hi, dev_kw=dict(pdelay=59 * US, plen=280 * US)), "accepted"),
        ("reset low 500 us (below 660)", SEL_R, dict(chip=dict(short, rst=500 * US)), "rejected"),
        ("reset low 730 us (above 720)", SEL_R, dict(chip=dict(short, rst=730 * US)), "rejected"),
        ("presence starts 70 us after release", SEL_R, dict(dev_kw=dict(pdelay=70 * US)), "rejected"),
        ("presence low 290 us", SEL_R, dict(dev_kw=dict(plen=290 * US)), "rejected"),
        ("write 1 low 4 us (below 5)", SEL_R, dict(chip=dict(short, w1=4 * US)), "rejected"),
        ("slot 64 us (below 65)", SEL_R, dict(chip=dict(short, slot=64 * US, w0=60 * US)), "rejected"),
        ("write 0 low 50 us", SEL_W, dict(chip=dict(short, w0=50 * US)), "rejected"),
        ("recovery 4 us (slot 69 us, write 0 low 65 us)", SEL_W, dict(chip=dict(short, slot=69 * US)), "rejected"),
        ("transact returns a wrong acknowledge byte for the channel write", SEL_W, dict(mutate="reply"), "rejected"),
        ("chip drives the bus high after reset release", SEL_R,
         dict(highs=[(LEAD + 510 * US, LEAD + 520 * US)]), "rejected"),
        ("no presence pulse", SEL_R, dict(dev_kw=dict(present=False)), "rejected"),
        ("last read byte of the run not sent by the chip", SEL_R, dict(drop_last_low=True), "rejected"),
        ("transact returns a wrong read value", SEL_R, dict(mutate="reply"), "rejected"),
    ]
    ok = True
    for name, txns, kw, want_v in cases:
        verdict, why = _verdict(txns, **kw)
        print(f"{name} -> {verdict}" + (f": {why}" if why else ""))
        ok &= verdict == want_v
    if not ok:
        raise SystemExit("selftest: unexpected verdict")
    print("selftest passed")


def seeds(n=20):
    for seed in range(n):
        txns = transactions(random.Random(seed))
        assert len(txns) >= 3 and len({repr(t) for t in txns}) >= 3
        verdict, why = _verdict(txns)
        print(f"seed {seed}: {verdict}" + (f": {why}" if why else ""))
        if verdict != "accepted":
            raise SystemExit(1)
    print(f"{n} seeds passed")


if __name__ == "__main__":
    import sys
    if "--seeds" in sys.argv:
        seeds()
    else:
        selftest()
    sys.exit(0)
