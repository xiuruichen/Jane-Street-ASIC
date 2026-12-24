"""Blind round, protocol pca9571: NXP PCA9571 8-bit I2C output expander. Chip is the I2C-bus master.

Spec: NXP PCA9571 datasheet, Rev. 2, 21 September 2018: device address 7.1 (Fig. 4), write 8.2 (Fig. 10), read 8.3
(Fig. 11), dynamic characteristics Table 6, 1 MHz column. START, STOP, acknowledge: I2C-bus specification UM10204, 3.1.
Pins: P0 SDA, open drain, pulled up by the bench; P1 SCL. Clock 60 MHz: 1 us = 60 clocks.
"""
import random
import tempfile
from pathlib import Path

from harness import Fail
from lyrebird.trace import Recorder, sigrok, write_vcd

MAX_CLKS = 3_000_000           # 50 ms: 16 bytes of 9 bits plus START and STOP, enough down to about 5 kHz
TAIL = 10_000
SDA, SCL = 0, 1
ADDR = 0x25                    # 0100101b, fixed (7.1); 4Ah and 4Bh with the R/W bit
PRESET = 0x5C                  # output register before the run (a choice: the port was set earlier)

# Table 6, 1 MHz I2C-bus, in clocks, rounded up
T_PERIOD = 60                  # fSCL 1000 kHz maximum
T_LOW, T_HIGH = 30, 16         # 0.5 us, 0.26 us
T_HDSTA = T_SUSTA = T_SUSTO = 16   # 0.26 us
T_BUF = 30                     # 0.5 us
T_SUDAT = 3                    # 50 ns; tHD;DAT is 0
T_VD = 27                      # tVD;ACK, tVD;DAT 0.45 us maximum: the model answers this late

DECODER = "i2c:scl=scl:sda=sda,pca9571"


def transactions(rng):
    v = rng.sample(range(256), 5)       # five different values, so every written byte is told apart
    return [
        {"op": "read", "length": 1},
        {"op": "write", "data": [v[0]]},
        {"op": "read", "length": 1},
        {"op": "write", "data": [v[1], v[2]]},
        {"op": "read", "length": 2},
        {"op": "write_read", "data": [v[3]], "length": 1},
        {"op": "write_read", "data": [v[4]], "length": 2},
    ]


def expected(txns):
    """Per transaction: the bus as tokens "S", "P" and (byte, ack level, sender), plus the read bytes."""
    port, out = PRESET, []
    for t in txns:
        tok, rd = [], []
        if "data" in t:
            tok += ["S", (ADDR << 1, 0, "chip")] + [(d, 0, "chip") for d in t["data"]]
            port = t["data"][-1]
        if "length" in t:
            rd = [port] * t["length"]
            tok += ["S", (ADDR << 1 | 1, 0, "chip")]
            tok += [(d, int(i == len(rd) - 1), "device") for i, d in enumerate(rd)]
        out.append((tok + ["P"], rd))
    return out


# ---------------------------------------------------------------- device model

class Pca9571:
    """Follows 7.1, 8.2 and 8.3. Its SDA output changes T_VD after a falling SCL edge."""

    def __init__(self):
        self.port = PRESET
        self.scl = self.sda = 1
        self.out = 1            # level the device lets SDA have
        self.due = None         # (clock, level) of the next change of its output
        self.phase = "idle"
        self.sr = []

    def __call__(self, b, c):
        if self.due and c >= self.due[0]:
            self.out, self.due = self.due[1], None
        scl = b.pin(SCL) if b.driven(SCL) else 1
        chip = b.pin(SDA) if b.driven(SDA) else 1
        sda = chip & self.out
        if scl and self.scl and sda != self.sda:
            self.phase, self.sr = ("idle" if sda else "addr"), []
            self.due = None
            self.out = 1
        elif scl and not self.scl:
            self.rise(sda)
        elif self.scl and not scl:
            self.due = (c + T_VD, self.fall())
        self.scl, self.sda = scl, sda
        b.set_in(SDA, sda)
        b.set_in(SCL, scl)

    def rise(self, sda):
        if self.phase in ("addr", "write"):
            self.sr.append(sda)
        elif self.phase == "rack":
            self.phase = "idle" if sda else "read"      # no acknowledge from the master ends the read
            self.k = 0

    def fall(self):
        """Level of the device's SDA in the SCL low (and high) that now begins."""
        if self.phase in ("addr", "write") and len(self.sr) == 8:
            v = int("".join(map(str, self.sr)), 2)
            self.sr = []
            if self.phase == "addr":
                if v >> 1 != ADDR:
                    self.phase = "idle"
                    return 1
                self.next = "read" if v & 1 else "write"
            else:
                self.port, self.next = v, "write"
            self.phase = "ack"
            return 0
        if self.phase == "ack":
            self.phase, self.k = self.next, 0
        if self.phase == "read":
            if self.k == 8:
                self.phase = "rack"
                return 1
            self.k += 1
            return (self.port >> (8 - self.k)) & 1
        return 1


def attach(bench):
    dev = Pca9571()
    bench.devices.append(dev)
    bench.add_net("scl", lambda b: b.pin(SCL) if b.driven(SCL) else 1)
    bench.add_net("sda", lambda b: (b.pin(SDA) if b.driven(SDA) else 1) & dev.out)
    bench.add_net("chip", lambda b: b.pin(SDA) if b.driven(SDA) else 1)
    bench.add_net("high", lambda b: int(b.driven(SDA) and b.pin(SDA)))
    return dev


# ---------------------------------------------------------------- check

def us(n):
    return f"{n} clocks ({n / 60:.2f} us)"


def need(n, least, what, c):
    if n < least:
        raise Fail(f"{what} {us(n)} at clock {c}, minimum {us(least)}")


def tokens(rec, start):
    """Read the bus from the pin trace: "S", "P" and bits (level, level the chip leaves on SDA), checking Table 6."""
    ch = rec.changes
    times = sorted({t for n in ("scl", "sda", "chip") for t, _ in ch[n] if t > start})
    scl, sda, chip = (rec.level_at(n, start) for n in ("scl", "sda", "chip"))
    if not (scl and sda):
        raise Fail("SCL and SDA must both be high when setup returns")
    out = []
    rise = fall = first = stop = data = None
    busy = False
    for t in times:
        s2, d2, c2 = (rec.level_at(n, t) for n in ("scl", "sda", "chip"))
        if s2 and scl and c2 != chip and d2 == sda:
            raise Fail(f"the chip changed its SDA output at clock {t} while SCL is high")
        if d2 != sda and s2 and scl:
            if not d2:                                  # START or repeated START
                if busy:
                    need(t - rise, T_SUSTA, "repeated START set-up time (tSU;STA)", t)
                elif stop is not None:
                    need(t - stop, T_BUF, "bus free time between STOP and START (tBUF)", t)
                out.append(("S", t))
                busy, first = True, t
            else:
                if not busy:
                    raise Fail(f"STOP without START at clock {t}")
                need(t - rise, T_SUSTO, "STOP set-up time (tSU;STO)", t)
                out.append(("P", t))
                busy, stop, rise = False, t, None
        if s2 and not scl:
            if not busy:
                raise Fail(f"SCL rises at clock {t} outside a message")
            need(t - fall, T_LOW, "SCL low (tLOW)", fall)
            if c2 != chip:
                raise Fail(f"SDA changes together with the rising SCL edge at clock {t}")
            if data is not None:
                need(t - data, T_SUDAT, "data set-up time (tSU;DAT)", data)
            if rise is not None:
                need(t - rise, T_PERIOD, "SCL period (fSCL)", rise)
            rise = t
            out.append(((d2, c2), t))
        if scl and not s2:
            if not busy:
                raise Fail(f"SCL falls at clock {t} without a START")
            if first is not None:
                need(t - first, T_HDSTA, "START hold time (tHD;STA)", first)
                first = None
            if rise is not None:
                need(t - rise, T_HIGH, "SCL high (tHIGH)", rise)
            fall, data = t, None
        if not s2 and c2 != chip:
            data = t
        scl, sda, chip = s2, d2, c2
    if busy or not (scl and sda):
        raise Fail("the bus is not idle (SCL and SDA high after a STOP) at the end of the run")
    return out


def compare(bus, want):
    """The bits before a repeated START or a STOP include one SCL high in which SDA then moves: it is not a data bit."""
    msgs, cur = [], None
    for tok, t in bus:
        if tok in ("S", "P"):
            if cur is not None and cur["bits"]:
                cur["bits"].pop()                       # the SCL high that holds the START or STOP edge
            if tok == "S" and (not msgs or msgs[-1][-1] == "P"):
                msgs.append([])
            if cur is not None:
                msgs[-1 if tok == "P" or msgs[-1] else -2].append(cur["bits"])
            msgs[-1].append(tok)
            cur = {"bits": []} if tok == "S" else None
        else:
            cur["bits"].append(tok)
    if len(msgs) != len(want):
        raise Fail(f"{len(msgs)} messages (START to STOP) on the bus, expected {len(want)}")
    for i, (msg, (tok, _)) in enumerate(zip(msgs, want)):
        exp = []
        for k in tok:
            if k in ("S", "P"):
                exp.append(k)
                if k == "S":
                    exp.append([])
            else:
                exp[-1].append(k)
        if [k for k in msg if isinstance(k, str)] != [k for k in exp if isinstance(k, str)]:
            raise Fail(f"txn {i}: conditions {[k for k in msg if isinstance(k, str)]}, "
                       f"expected {[k for k in exp if isinstance(k, str)]} (S START or repeated START, P STOP)")
        for bits, wanted in zip([k for k in msg if isinstance(k, list)], [k for k in exp if isinstance(k, list)]):
            for n, (val, ack, sender) in enumerate(wanted):
                part = bits[9 * n:9 * n + 9]
                if len(part) < 9:
                    raise Fail(f"txn {i}: byte {n} has {len(part)} clock pulses, expected 9")
                got = int("".join(str(b) for b, _ in part[:8]), 2)
                own = [c for _, c in part[:8]]
                if sender == "device" and 0 in own:
                    raise Fail(f"txn {i}: the chip pulls SDA low while the device sends byte {n}")
                if got != val:
                    raise Fail(f"txn {i}: byte {n} on the bus is {got:02X}, expected {val:02X}")
                if sender == "chip" and part[8][1] == 0:
                    raise Fail(f"txn {i}: the chip pulls SDA low in the device's acknowledge bit of byte {n}")
                if part[8][0] != ack:
                    raise Fail(f"txn {i}: acknowledge bit of byte {n} is {part[8][0]}, expected {ack}")
            if len(bits) != 9 * len(wanted):
                raise Fail(f"txn {i}: {len(bits)} clock pulses after a START, expected {9 * len(wanted)}")


def readback(rec, start, tmp):
    vcd = Path(tmp) / "pca9571.vcd"
    write_vcd(vcd, rec, names=["scl", "sda"], real=True)
    return [t for _, t in sigrok(vcd, DECODER, "pca9571=value", downsample=1) if t.startswith("Outputs")]


def check(state, bench, txns, replies, tmp):
    rec, start = bench.rec, bench.setup_done
    if rec.level_at("high", start) or any(lv and t >= start for t, lv in rec.changes["high"]):
        raise Fail("the chip drove SDA high: it is open drain, release the pin to send a 1")
    want = expected(txns)
    compare(tokens(rec, start), want)
    if len(replies) != len(txns):
        raise Fail(f"transact returned {len(replies)} results for {len(txns)} transactions")
    for i, (_, rd) in enumerate(want):
        if rd and (replies[i] is None or list(replies[i]) != rd):
            raise Fail(f"txn {i}: transact returned {replies[i]}, expected {rd}")
    lines = []
    for t, (_, rd) in zip(txns, want):
        lines += [f"Outputs set: {d:02X}" for d in t.get("data", [])] + [f"Outputs read: {d:02X}" for d in rd]
    got = readback(rec, start, tmp)
    if got != lines:
        raise Fail(f"the independent decoder read {got}, expected {lines}")


# ---------------------------------------------------------------- selftest

class FakeBench:
    def __init__(self):
        self.rec = Recorder([])
        self.nets, self.devices = {}, []
        self.setup_done, self.cycle = 100, 0
        self.scl, self.sda, self.push = 1, 1, 0
        self.ext_uio = 3

    def pin(self, p):
        return self.scl if p == SCL else self.sda

    def driven(self, p):
        return True if p == SCL else (self.sda == 0 or bool(self.push))

    def set_in(self, p, v):
        self.ext_uio = (self.ext_uio & ~(1 << p)) | ((v & 1) << p)

    def add_net(self, name, fn):
        self.nets[name] = fn
        self.rec.names.append(name)
        self.rec.changes[name] = []
        self.rec._last[name] = None


GOOD = dict(lo=42, hi=30, hd=8, sta=20, susta=20, susto=20, buf=60, addr=ADDR, ackall=False, sample=0, push=0, skip=None,
            hold_ack=False, extra=False)


def master(t, k):
    """Open-loop master: yields (clocks to wait, scl, sda); a wait of None samples SDA into the reply."""
    def bits(vals):
        for v in vals:
            yield k["hd"], 0, None
            yield k["lo"] - k["hd"], 0, v
            yield k["hi"], 1, v

    def send(v):
        yield from bits([(v >> i) & 1 for i in range(7, -1, -1)] + [0 if k["hold_ack"] else 1])

    def start(first):
        if not first:
            yield k["hd"], 0, None
            yield k["lo"] - k["hd"], 0, 1
            yield k["susta"], 1, 1
        yield k["sta"], 1, 0

    first = True
    if "data" in t:
        yield from start(first)
        first = False
        yield from send(k["addr"] << 1)
        for d in t["data"]:
            yield from send(d)
    if "length" in t:
        yield from start(first)
        yield from send(k["addr"] << 1 | 1)
        for n in range(t["length"]):
            last = n == t["length"] - 1 and not k["ackall"]
            for _ in range(8):
                yield k["hd"], 0, None
                yield k["lo"] - k["hd"], 0, 1
                yield "sample", 1, 1
                yield k["hi"], 1, 1
            yield from bits([int(last)])
    if k["extra"]:
        yield from bits([1])
    yield k["hd"], 0, None
    yield k["lo"] - k["hd"], 0, 0
    yield k["susto"], 1, 0
    yield k["buf"], 1, 1


def run_fake(txns, **kw):
    k = dict(GOOD, **kw)
    fb = FakeBench()
    fb.push = k["push"]
    dev = attach(fb)
    log = []

    def step(n):
        for _ in range(n):
            for d in fb.devices:
                d(fb, fb.cycle)
            fb.rec.log(fb.cycle, **{n_: f(fb) for n_, f in fb.nets.items()})
            log.append((fb.ext_uio >> SDA) & 1)
            fb.cycle += 1

    step(200)
    replies = []
    for i, t in enumerate(txns):
        if i == k["skip"]:
            replies.append(expected(txns)[i][1])
            continue
        got = []
        for wait, scl, sda in master(t, k):
            fb.scl = scl
            if sda is not None:
                fb.sda = sda
            if wait == "sample":
                got.append(log[-1 - k["sample"]])
            else:
                step(wait)
        replies.append([int("".join(map(str, got[j:j + 8])), 2) for j in range(0, len(got), 8)])
    step(500)
    return fb, dev, replies


def _verdict(txns, reply=None, **kw):
    fb, dev, replies = run_fake(txns, **kw)
    if reply:
        replies = reply(replies)
    try:
        check(dev, fb, txns, replies, tempfile.mkdtemp())
        return "accepted", None
    except Fail as e:
        return "rejected", str(e)


def selftest():
    full = transactions(random.Random(7))
    part = full[1:4]
    legal = dict(lo=44, hi=16, hd=0, sta=16, susta=16, susto=16, buf=30)
    cases = [
        ("normal waveform", full, {}, "accepted"),
        ("legal minimums: 1 MHz, high 16, START, STOP and repeated START times 16, bus free 30, hold 0", full, legal,
         "accepted"),
        ("legal minimum low 30 clocks, high 30, data set-up 3", full, dict(lo=30, hi=30, hd=27), "accepted"),
        ("legal: 20 kHz", part, dict(lo=1500, hi=1500), "accepted"),
        ("SCL high 15", part, dict(legal, lo=45, hi=15), "rejected"),
        ("SCL low 29", part, dict(lo=29, hi=31, hd=0), "rejected"),
        ("SCL period 59", part, dict(lo=30, hi=29), "rejected"),
        ("data set-up 2", part, dict(lo=30, hd=28), "rejected"),
        ("START hold 15", part, dict(sta=15), "rejected"),
        ("repeated START set-up 15", full, dict(susta=15), "rejected"),
        ("STOP set-up 15", part, dict(susto=15), "rejected"),
        ("bus free 29", part, dict(buf=29), "rejected"),
        ("wrong device address", part, dict(addr=0x24), "rejected"),
        ("last read byte acknowledged", part, dict(ackall=True), "rejected"),
        ("chip holds SDA low in the device's acknowledge bit", part, dict(hold_ack=True), "rejected"),
        ("SDA driven high", part, dict(push=1), "rejected"),
        ("one clock pulse too many before STOP", part, dict(extra=True), "rejected"),
        ("a message is missing", full, dict(skip=3), "rejected"),
        ("chip samples SDA before the device's data is valid", full, dict(sample=20), "rejected"),
        ("wrong value returned", full, dict(reply=lambda r: r[:2] + [[r[2][0] ^ 1]] + r[3:]), "rejected"),
        ("wrong data byte written", part, dict(wrong=True), "rejected"),
    ]
    ok = True
    for name, txns, kw, want in cases:
        kw = dict(kw)
        if kw.pop("wrong", False):
            fb, dev, replies = run_fake([dict(part[0], data=[part[0]["data"][0] ^ 0x10])] + part[1:])
            try:
                check(dev, fb, txns, replies, tempfile.mkdtemp())
                verdict, why = "accepted", None
            except Fail as e:
                verdict, why = "rejected", str(e)
        else:
            verdict, why = _verdict(txns, **kw)
        print(f"{name} -> {verdict}" + (f": {why}" if why else ""))
        ok &= verdict == want
    # the decoder on its own: a different byte on the wire gives a different readback
    a, b = (run_fake([{"op": "write", "data": [d]}])[0] for d in (0x12, 0x13))
    ra, rb = (readback(x.rec, x.setup_done, tempfile.mkdtemp()) for x in (a, b))
    print("decoder alone:", ra, rb)
    ok &= ra == ["Outputs set: 12"] and rb == ["Outputs set: 13"]
    if not ok:
        raise SystemExit("selftest: unexpected verdict")
    print("selftest passed")


def seeds(n=20):
    for s in range(n):
        txns = transactions(random.Random(s))
        assert len({repr(t) for t in txns}) >= 5
        verdict, why = _verdict(txns)
        if verdict != "accepted":
            raise SystemExit(f"seed {s}: {why}")
    print(f"{n} seeds passed")


if __name__ == "__main__":
    import sys
    seeds() if "--seeds" in sys.argv else selftest()
