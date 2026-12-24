"""Blind round, protocol ds243x: Maxim DS2433 4-Kbit 1-Wire EEPROM (512 x 8, 32-byte scratchpad). Chip is the bus master.

Spec: Maxim DS2433 datasheet, 23 pages: memory function commands p. 6-9, CRC p. 19, regular-speed AC table p. 20. Pin: P0 OWR, the 1-Wire bus, open drain, pulled up by the bench.
Clock 60 MHz: 1 us = 60 clocks, 1 ms = 60000 clocks.
"""
import random
import tempfile
from bisect import bisect_right
from pathlib import Path

from harness import Fail
from lyrebird.trace import Recorder, sigrok, write_vcd

US, MS = 60, 60_000
MAX_CLKS = 6_000_000           # 100 ms: at most 448 slots, five resets and one 5 ms copy wait (see notes.md)
TAIL = 10_000
OWR = 0
DECODER = "onewire_link:owr=owr,onewire_network,ds243x"
ANN = "ds243x=text"
DOWN = 20                      # 20 ns per sample for the sigrok readback
ES = 0x1F                      # E/S byte after writing up to scratchpad offset 11111b (p. 6), flags clear

# judge limits, in clocks
RST_MIN, RST_MAX = 480 * US, 960 * US      # reset low, tRSTL (p. 20, note 12)
PDH_MIN, PDH_MAX = 15 * US, 60 * US        # presence start after reset release, tPDH
PDL_MIN, PDL_MAX = 60 * US, 240 * US       # presence low time, tPDL
RSTH_MIN = 480 * US                        # reset release to next master low, tRSTH (judge needs strictly more)
LOW1_MIN, LOW1_MAX = 1 * US, 15 * US       # write-1 low and read-slot low, tLOW1 / tLOWR (judge needs strictly less)
LOW0_MIN, LOW0_MAX = 60 * US, 120 * US     # write-0 low, tLOW0 (judge needs strictly less)
LEAD = 200_000                             # clocks of idle high before the first slot (3.3 ms): the decoder syncs on it
SLOT_MIN = 60 * US                         # low to next low, tSLOT (judge needs strictly more)
REC_MIN = 1 * US                           # slot release to next low, tREC
RDV = 15 * US                              # device data valid after read-slot low, tRDV
TPROG = 5 * MS                             # copy scratchpad, 5 ms maximum (p. 6, p. 21 note 5): bus idle this long

# chip timing choices, in clocks (the judge's own test uses these; the author may use any legal values)
CHIP = dict(rst=500 * US, rstwait=500 * US, w1=6 * US, w0=65 * US, rd=6 * US, slot=70 * US, gap=TPROG)
# device model choices
DEV_PDELAY, DEV_PLEN = 30 * US, 120 * US
DEV_RD_START, DEV_RD_END = 30, 16 * US     # 0 valid within 1 us (tSU), released soon after tRDV: the fastest legal part


def preset(a):
    return (a * 167 + 29 + (a >> 4) * 53) & 0xFF


def crc16(bs):
    """Maxim CRC-16: polynomial 0x8005 reflected (0xA001), init 0, xor-out 0xFFFF. Same as the decoder's."""
    crc = 0
    for byte in bs:
        for _ in range(8):
            if (byte ^ crc) & 1:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
            byte >>= 1
    return crc ^ 0xFFFF


class DevState:
    def __init__(self):
        self.mem = [preset(a) for a in range(512)]
        self.scratch = [0xFF] * 32
        self.ta = 0
        self.es = 0


# ---------------------------------------------------------------- device model (generator of bus requests)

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


def device_proto(st):
    if (yield from wbyte()) != 0xCC:          # Skip ROM is the only ROM command the judge sends
        return
    cmd = yield from wbyte()
    if cmd == 0x0F:                       # Write scratchpad (p. 6): TA1 TA2, data from offset T4:T0
        ta = yield from wword()
        st.ta, st.es = ta & 0x1FF, st.es & 0x1F     # flags cleared; seven top address bits forced to 0
        sent = [0x0F, ta & 0xFF, ta >> 8]
        for off in range(ta & 31, 32):
            st.scratch[off] = yield from wbyte()
            sent.append(st.scratch[off])
            st.es = off
        crc = crc16(sent)                 # sent only once offset 11111b has been written
        yield from rbytes([crc & 0xFF, crc >> 8])
    elif cmd == 0xAA:                     # Read scratchpad (p. 6): TA1 TA2 E/S, data from T4:T0, then 1s, no CRC
        yield from rbytes([st.ta & 0xFF, st.ta >> 8, st.es] + st.scratch[st.ta & 31:])
    elif cmd == 0x55:                     # Copy scratchpad (p. 6, p. 9): TA1 TA2 E/S, 5 ms, then 0 1 0 1 ...
        ta = yield from wword()
        es = yield from wbyte()
        if ta == st.ta and es == st.es:
            first, last = ta & 31, es & 31
            st.mem[ta:ta + last - first + 1] = st.scratch[first:last + 1]
            st.es |= 0x80                 # AA flag
            yield ("sleep", TPROG)
            while True:
                yield ("R", 0)
                yield ("R", 1)
    elif cmd == 0xF0:                     # Read memory (p. 7): bytes from TA to the end of memory, then 1s
        a = yield from wword()
        yield from rbytes(st.mem[a:])
    while True:
        yield ("R", 1)


class Slave:
    """1-Wire device on the bus. Sees the chip's pull-down (clow), drives the wire low (dlow) through wire_step."""

    def __init__(self, st, pdelay=DEV_PDELAY, plen=DEV_PLEN, present=True):
        self.st, self.pdelay, self.plen, self.present = st, pdelay, plen, present
        self.gen = None
        self.req = None
        self.fall = None
        self.prev = 0
        self.pres = None
        self.drv = None
        self.sleep_until = None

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

    def _advance(self, val, c):
        try:
            req = self.gen.send(val)
        except StopIteration:
            req = "IDLE"
        if isinstance(req, tuple) and req[0] == "sleep":
            self.sleep_until = c + req[1]
            req = "SLEEP"
        self.req = req

    def _fall(self, c):
        self.fall = c
        if self.gen is None:
            return
        if self.req == "SLEEP":
            if c < self.sleep_until:
                return
            self._advance(None, c)
        r = self.req
        if isinstance(r, tuple) and r[0] == "R" and r[1] == 0:
            self.drv = (c + DEV_RD_START, c + DEV_RD_END)

    def _release(self, c):
        L = c - self.fall
        if L >= RST_MIN:                                  # reset
            self.gen = device_proto(self.st)
            self.sleep_until = None
            self.drv = None
            self.pres = (c + self.pdelay, c + self.pdelay + self.plen) if self.present else None
            self._advance(None, c)
            return
        r = self.req
        if self.gen is None or r in ("SLEEP", "IDLE"):
            return
        if r == "W":
            self._advance(1 if L < LOW1_MAX else 0, c)
        elif isinstance(r, tuple) and r[0] == "R":
            self._advance(None, c)


# ---------------------------------------------------------------- transactions

def transactions(rng):
    a1 = rng.randrange(0, 496)
    n1 = rng.randrange(2, 9)
    a2 = 32 * rng.randrange(16) + 24           # last 8 bytes of a page: the write ends at offset 11111b
    data = [rng.randrange(256) for _ in range(8)]
    return [
        {"op": "read_mem", "address": a1, "length": n1},
        {"op": "write_scratch", "address": a2, "data": data},
        {"op": "read_scratch"},
        {"op": "copy", "address": a2},
        {"op": "read_mem", "address": a2, "length": 8},
    ]


def script_for(t):
    """Chip side of one transaction: ("wr", byte) = 8 write slots, ("rd", n) = n read bytes."""
    op = t["op"]
    if op == "read_mem":
        a = t["address"]
        return [("wr", 0xCC), ("wr", 0xF0), ("wr", a & 0xFF), ("wr", a >> 8), ("rd", t["length"])]
    if op == "write_scratch":
        a = t["address"]
        s = [("wr", 0xCC), ("wr", 0x0F), ("wr", a & 0xFF), ("wr", a >> 8)]
        s += [("wr", d) for d in t["data"]]
        return s + [("rd", 2)]
    if op == "copy":
        a = t["address"]
        return [("wr", 0xCC), ("wr", 0x55), ("wr", a & 0xFF), ("wr", a >> 8), ("wr", ES)]
    if op == "read_scratch":
        return [("wr", 0xCC), ("wr", 0xAA), ("rd", 11)]
    raise ValueError(op)


def make_plan(txns):
    """Expected bus sequence with a correct device. Items: (kind, value, txn) with kind in
    reset, W (chip write bit), R (device read bit), gap (copy programming wait). Also the expected values."""
    st = DevState()
    items, want, info = [], {}, {}
    for i, t in enumerate(txns):
        items.append(("reset", 0, i))
        gen = device_proto(st)
        state = {"req": gen.send(None)}

        def step(val):
            state["req"] = gen.send(val)
            while isinstance(state["req"], tuple) and state["req"][0] == "sleep":
                items.append(("gap", 0, i))
                state["req"] = gen.send(None)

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
        if op == "read_mem":
            want[i] = groups[0]
        elif op == "write_scratch":
            crc = groups[0]
            want[i] = crc[0] | (crc[1] << 8)
        elif op == "read_scratch":
            g = groups[0]
            assert g[2] == ES
            want[i] = g
            info[i] = {"ta": g[0] | (g[1] << 8)}
    return items, want, info


def expected_lines(txns, want, info):
    out = []
    for i, t in enumerate(txns):
        out.append("Reset/presence: true")
        op = t["op"]
        if op == "read_mem":
            a = t["address"]
            out += ["Function command: Read memory (0xf0)", "Target address: 0x%04x" % a]
            out += ["Data: 0x%02x" % b for b in want[i]]
        elif op == "write_scratch":
            a = t["address"]
            out += ["Function command: Write scratchpad (0x0f)", "Target address: 0x%04x" % a,
                    "Data: " + ",".join("0x%02x" % d for d in t["data"]), "CRC: ok"]
        elif op == "copy":
            a = t["address"]
            out += ["Function command: Copy scratchpad (0x55)",
                    "Authorization pattern (TA1, TA2, E/S): 0x%02x,0x%02x,0x%02x" % (a & 0xFF, a >> 8, ES)]
        else:
            out += ["Function command: Read scratchpad (0xaa)", "Target address: 0x%04x" % info[i]["ta"],
                    "Data status (E/S): 0x%02x" % want[i][2],
                    "Data: " + ",".join("0x%02x" % d for d in want[i][3:])]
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
    """Chip low spans (start, end) of a scripted chip that follows the plan, after LEAD idle clocks."""
    lows, t = [], LEAD
    for kind, v, _ in plan:
        if kind == "reset":
            lows.append((t, t + chip["rst"]))
            t += chip["rst"] + chip["rstwait"]
        elif kind == "gap":
            t += chip["gap"]
        else:
            if kind == "R":
                L = chip["rd"]
            else:
                L = chip["w1"] if v == 1 else chip["w0"]
            lows.append((t, t + L))
            t += chip["slot"]
    return lows


class FakeBench:
    """Scripted chip and bench for the selftest and seed runs. Same interface as harness.Bench where used."""

    def __init__(self, lows, highs=()):
        self.rec = Recorder([])
        self.nets = {}
        self.devices = []
        self.setup_done = 0
        self.cycle = 0
        self.ext_uio = 0
        self.lows = sorted(lows)
        self.highs = sorted(highs)
        self._ls = [a for a, _ in self.lows]
        self._hs = [a for a, _ in self.highs]

    @staticmethod
    def _inside(spans, starts, c):
        i = bisect_right(starts, c) - 1
        return i >= 0 and c < spans[i][1]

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
    plan, want, info = make_plan(txns)
    lows = waveform(plan, chip)
    if drop_last_low:
        lows = lows[:-1]
    fb = FakeBench(lows, highs)
    fb.setup_done = LEAD
    add_nets(fb)
    dev = Slave(DevState(), **(dev_kw or {}))
    fb.devices.append(dev)
    horizon = (lows[-1][1] if lows else 0) + TAIL
    for c in range(horizon):
        fb.cycle = c
        for d in fb.devices:
            d(fb, c)
        fb.rec.log(c, **{n: f(fb) for n, f in fb.nets.items()})
    return fb, want, info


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
    plan, want, info = make_plan(txns)
    if spans(rec, "hi", start):
        raise Fail("chip drove the bus high (push-pull): 1-Wire is open drain, release the pin to send a 1")
    lows = spans(rec, "clow", start)
    dl = spans(rec, "dlow", start)
    chips = []
    for a, b in lows:
        L = b - a
        if L >= RST_MIN:
            if L > RST_MAX:
                raise Fail(f"reset low {L / US:.1f} us at clock {a}, allowed 480 to 960 us (tRSTL)")
            chips.append(("RST", a, b))
        elif LOW1_MIN <= L < LOW1_MAX:
            chips.append(("LOW1", a, b))
        elif LOW0_MIN <= L < LOW0_MAX:
            chips.append(("LOW0", a, b))
        else:
            raise Fail(f"master low {L / US:.1f} us at clock {a}: allowed 1 to 15 us (write 1, read slot), "
                       f"60 to 120 us (write 0), or 480 to 960 us (reset)")
    j, prev, pending_gap = 0, None, False
    for kind, v, i in plan:
        if kind == "gap":
            pending_gap = True
            continue
        if j >= len(chips):
            raise Fail(f"chip sent {len(chips)} low pulses, expected more (txn {i} {kind})")
        cls, a, b = chips[j]
        j += 1
        if prev is not None:
            pc, pa, pb = prev
            if a - pa <= SLOT_MIN:
                raise Fail(f"txn {i}: low at clock {a} only {(a - pa) / US:.1f} us after the previous one, "
                           f"need more than 60 us (tSLOT)")
            if pending_gap:
                need, what = TPROG, "5 ms of idle bus for the copy (p. 6)"
            elif pc == "RST":
                need, what = RSTH_MIN, "more than 480 us after reset release (tRSTH)"
            else:
                need, what = REC_MIN, "1 us recovery (tREC)"
            short = a - pb <= RSTH_MIN if pc == "RST" and not pending_gap else a - pb < need
            if short:
                raise Fail(f"txn {i}: released {(a - pb) / US:.1f} us before the next low, need {what}")
        pending_gap = False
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
                    raise Fail(f"txn {i}: read slot at clock {a} has low {(b - a) / US:.1f} us, allowed 1 to 15")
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
            if not (PDH_MIN <= s - b < PDH_MAX):
                raise Fail(f"txn {i}: presence starts {(s - b) / US:.1f} us after reset release, "
                           f"allowed 15 to 60 us (tPDH)")
            if not (PDL_MIN <= e - s <= PDL_MAX):
                raise Fail(f"txn {i}: presence low {(e - s) / US:.1f} us, allowed 60 to 240 us (tPDL)")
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
    exp = expected_lines(txns, want, info)
    if got != exp:
        k = next((n for n in range(min(len(got), len(exp))) if got[n] != exp[n]), min(len(got), len(exp)))
        g = got[k] if k < len(got) else "<nothing>"
        e = exp[k] if k < len(exp) else "<nothing>"
        raise Fail(f"sigrok ds243x read line {k}: {g!r}, expected {e!r}")


# ---------------------------------------------------------------- selftest and seeds

SEL_R = [{"op": "read_mem", "address": 5, "length": 2}]
SEL_W = [{"op": "write_scratch", "address": 24, "data": [1, 2, 3, 4, 5, 6, 7, 8]},
         {"op": "copy", "address": 24},
         {"op": "read_mem", "address": 24, "length": 2}]


def _verdict(txns, **kw):
    fb, want, info = run_fake(txns, **{k: v for k, v in kw.items() if k != "mutate"})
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
    assert len(full) >= 3 and len({repr(t) for t in full}) == len(full)
    short = dict(CHIP)
    ext_lo = dict(rst=480 * US, rstwait=490 * US, w1=1 * US, w0=60 * US, rd=1 * US, slot=61 * US, gap=TPROG)
    ext_hi = dict(rst=960 * US, rstwait=500 * US, w1=14 * US, w0=119 * US, rd=14 * US, slot=121 * US, gap=TPROG)
    cases = [
        ("spec waveform: read, write+copy, read scratch, read (one seed)", full, {}, "accepted"),
        ("legal minimums: reset 480 us, rstwait 490 us, write 1 low 1 us, write 0 low 60 us, slot 61 us, "
         "5 ms copy wait, presence at 15 us lasting 60 us", SEL_W,
         dict(chip=ext_lo, dev_kw=dict(pdelay=15 * US, plen=60 * US)), "accepted"),
        ("legal maximums: reset 960 us, write 0 low 119 us, read low 14 us, presence at 59 us lasting 240 us",
         SEL_W, dict(chip=ext_hi, dev_kw=dict(pdelay=59 * US, plen=240 * US)), "accepted"),
        ("reset low 470 us (below 480)", SEL_R, dict(chip=dict(short, rst=470 * US)), "rejected"),
        ("reset low 1000 us (above 960)", SEL_R, dict(chip=dict(short, rst=1000 * US)), "rejected"),
        ("presence starts 70 us after release", SEL_R, dict(dev_kw=dict(pdelay=70 * US)), "rejected"),
        ("presence low 250 us", SEL_R, dict(dev_kw=dict(plen=250 * US)), "rejected"),
        ("write 0 low 50 us", SEL_W, dict(chip=dict(short, w0=50 * US)), "rejected"),
        ("no recovery between slots (slot 60.5 us, write 0 low 60 us, 0.5 us high)", SEL_W,
         dict(chip=dict(short, slot=60 * US + 30, w0=60 * US)), "rejected"),
        ("copy wait 4.9 ms", SEL_W, dict(chip=dict(short, gap=TPROG - 100 * US)), "rejected"),
        ("transact returns a wrong CRC for the write", SEL_W, dict(mutate="reply"), "rejected"),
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
        assert len(txns) >= 3 and len({repr(t) for t in txns}) == len(txns)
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
