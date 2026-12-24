"""Blind round, protocol rfm12: HopeRF RFM12 FSK transceiver, serial control interface. Chip is the controller.

Spec: HopeRF RFM12 datasheet, "Control Interface" with its timing table (p. 11), control commands (p. 12 to 22), FIFO read
(p. 18 and 24), status read (p. 22). Pins: P0 nSEL, P1 SCK, P2 SDI, P3 SDO (from the device). Clock 60 MHz: 16.67 ns.
"""
import random
import tempfile
from pathlib import Path

from harness import Fail
from lyrebird.trace import Recorder, sigrok, write_vcd

MAX_CLKS = 3_000_000           # 50 ms
TAIL = 2000
SEL, SCK, SDI, SDO = 0, 1, 2, 3

# timing table p. 11, in clocks, rounded up
T_CH = T_CL = 2                # 25 ns
T_SS = T_SH = 1                # 10 ns
T_SHI = 2                      # 25 ns
T_DS = T_DH = 1                # 5 ns
T_OD = 1                       # 10 ns: SDO of the model changes one clock after the edge
T_FIFO = 24                    # p. 24: fSCK at most fref/4 during FIFO access, 10 MHz crystal: 2.5 MHz, 400 ns

FFIT, POR, FFEM = 0x8000, 0x4000, 0x0200
AIR_BITS = 0x01FF              # RSSI, DQD, CRL, ATGL and the five offset bits: set by the radio signal
AIR = {}                       # what the radio receives in this run; drawn with the transactions, unknown to the submission

SPI = "spi:clk=sck:mosi=sdi:miso=sdo:cs=sel,rfm12"


def transactions(rng):
    AIR["fifo"] = rng.sample(range(256), 2)
    AIR["bits"] = rng.sample(range(1, 512), 2)
    level = rng.randrange(1, 9)
    return [
        {"op": "status"},
        {"op": "write", "word": 0x80C0 | rng.randrange(64)},                            # el, ef; band, capacitance
        {"op": "write", "word": 0xC000 | rng.randrange(8) << 5 | rng.randrange(16)},    # clock output, low battery
        {"op": "write", "word": 0x82D8 | rng.randrange(2)},                             # receiver on; dc
        {"op": "write", "word": 0xCA03 | level << 4},                                   # FIFO level, ff, dr
        {"op": "status"},
        {"op": "fifo_read"},
        {"op": "fifo_read"},
        {"op": "status"},
        {"op": "write", "word": 0x8238 | rng.randrange(2)},                             # transmitter on; dc
        {"op": "write", "word": 0xB800 | rng.randrange(256)},                           # transmit register
    ]


def word(t):
    return {"status": 0x0000, "fifo_read": 0xB000}.get(t["op"], t.get("word"))


def expected_replies():
    """Values for transactions 0, 5, 6, 7 and 8 from p. 22: POR clears when read, FFIT and FFEM follow the FIFO."""
    a, b = AIR["bits"]
    return {0: POR | FFEM, 5: FFIT | a, 6: AIR["fifo"][0], 7: AIR["fifo"][1], 8: FFEM | b}


# ---------------------------------------------------------------- device model

class Rfm12:
    def __init__(self):
        self.sel, self.sck = 1, 0
        self.out, self.due = 0, None
        self.fifo, self.air = [], [0] + list(AIR["bits"])
        self.por, self.er, self.ff, self.ef, self.level = 1, 0, 0, 0, 8
        self.n = self.sr = self.shown = 0

    def ffit(self):
        return int(bool(self.er) and 8 * len(self.fifo) >= self.level)

    def status(self):
        return self.ffit() * FFIT | self.por * POR | (not self.fifo) * FFEM | (self.air[0] if self.air else 0)

    def bit(self):
        """Level on SDO for bit number n of the frame."""
        if self.n == 0:
            return self.shown >> 15
        if self.n > 15:
            return self.out
        if not self.sr >> (self.n - 1) & 1:                     # the first bit was 0: status read
            return self.shown >> (15 - self.n) & 1
        if self.n >= 8 and self.sr >> (self.n - 8) == 0xB0:
            return self.fifo[0] >> (15 - self.n) & 1 if self.fifo else 0
        return self.shown >> 15

    def execute(self, w):
        if not w & 0x8000:
            self.por = 0
            self.air = self.air[1:]
        elif w >> 8 == 0xB0:
            self.fifo = self.fifo[1:]
        elif w >> 8 == 0x80:
            self.ef = w >> 6 & 1
        elif w >> 8 in (0x82, 0xCA):
            had = self.er and self.ff
            if w >> 8 == 0x82:
                self.er = w >> 7 & 1
            else:
                self.ff, self.level = w >> 1 & 1, w >> 4 & 15
            if self.er and self.ff and self.ef and not had:
                self.fifo = list(AIR["fifo"])

    def __call__(self, b, c):
        if self.due and c >= self.due[0]:
            self.out, self.due = self.due[1], None
        sel, sck = b.pin(SEL), b.pin(SCK)
        if self.sel and not sel:
            self.n = self.sr = 0
            self.shown = self.status()
            self.due = (c + T_OD, self.bit())
        elif not sel and sck and not self.sck:
            self.sr = self.sr << 1 | b.pin(SDI)
            self.n += 1
        elif not sel and self.sck and not sck:
            self.due = (c + T_OD, self.bit())
        if sel and not self.sel:
            if self.n == 16:
                self.execute(self.sr)
            self.out, self.due = 0, None
        self.sel, self.sck = sel, sck
        b.set_in(SDO, self.out)


def attach(bench):
    dev = Rfm12()
    bench.devices.append(dev)
    for n, p in (("sel", SEL), ("sck", SCK), ("sdi", SDI)):
        bench.add_net(n, lambda b, p=p: b.pin(p))
        bench.add_net("drv_" + n, lambda b, p=p: int(b.driven(p)))
    bench.add_net("drv_sdo", lambda b: int(b.driven(SDO)))
    bench.add_net("sdo", lambda b: dev.out)
    return dev


# ---------------------------------------------------------------- check

def need(n, least, what, c):
    if n < least:
        raise Fail(f"{what} {n} clocks ({n * 50 / 3:.0f} ns) at clock {c}, minimum {least} clocks")


def frames(rec, start):
    out, fall = [], None
    for c, v in rec.changes["sel"]:
        if c <= start:
            continue
        if v == 0:
            fall = c
        elif fall is not None:
            out.append((fall, c))
            fall = None
    if fall is not None:
        raise Fail("nSEL is still low at the end of the run")
    return out


def check_frame(i, rec, fall, rise, t):
    sck = [(c, v) for c, v in rec.changes["sck"] if fall <= c <= rise]
    if rec.level_at("sck", fall) or rec.level_at("sck", rise) or (sck and sck[0][0] == fall):
        raise Fail(f"txn {i}: SCK must be low when nSEL falls and when it rises")
    ups, downs = [c for c, v in sck if v], [c for c, v in sck if not v]
    if len(ups) != 16:
        raise Fail(f"txn {i}: {len(ups)} SCK pulses while nSEL is low, expected 16")
    need(ups[0] - fall, T_SS, f"txn {i}: nSEL falling to SCK rising (tSS)", fall)
    need(rise - downs[-1], T_SH, f"txn {i}: SCK falling to nSEL rising (tSH)", rise)
    for u, d in zip(ups, downs):
        need(d - u, T_CH, f"txn {i}: SCK high (tCH)", u)
    for d, u in zip(downs, ups[1:]):
        need(u - d, T_CL, f"txn {i}: SCK low (tCL)", d)
    if t["op"] == "fifo_read":
        for a, b in zip(ups, ups[1:]):
            need(b - a, T_FIFO, f"txn {i}: SCK period during a FIFO read (2.5 MHz maximum)", a)
    edges = set(ups)
    for c, _ in rec.changes["sdi"]:
        if c in edges:              # tDS and tDH are one clock each: a change in the clock of the edge breaks both
            raise Fail(f"txn {i}: SDI changes together with the rising SCK edge at clock {c} (tDS, tDH)")
    got = int("".join(str(rec.level_at("sdi", c)) for c in ups), 2)
    if got != word(t):
        raise Fail(f"txn {i}: the chip sent {got:04X}h, expected {word(t):04X}h")


def readback(rec, start, tmp):
    vcd = Path(tmp) / "rfm12.vcd"
    write_vcd(vcd, rec, names=["sel", "sck", "sdi", "sdo"], real=True, start=start)
    return {k: [x for _, x in sigrok(vcd, SPI, f"rfm12={k}")] for k in ("cmd", "params", "return")}


def expected_text(txns):
    """Commands, set parameter bits and set status bits, in the decoder's words, worked out from the datasheet's tables."""
    cmd, par, ret = [], [], []
    names = ["RGIT/FFIT", "POR", "RGUR/FFOV", "WKUP", "EXT", "LBD", "FFEM", "RSSI/ATS", "DQD", "CRL", "ATGL"]
    power = ["Receiver chain", "Baseband circuit", "Transmission", "Synthesizer", "Crystal oscillator",
             "Low battery detector", "Wake-up timer", "Clock output off switch"]
    replies = expected_replies()
    for i, t in enumerate(txns):
        w = word(t)
        lo, hi = w & 255, w >> 8
        if t["op"] == "status":
            cmd.append("Status read command")
            ret += [n for k, n in enumerate(names) if replies[i] >> (15 - k) & 1] + ["AFC offset"]
        elif t["op"] == "fifo_read":
            cmd.append("FIFO read command")
            ret.append(f"Data: {replies[i]:02X}")
        elif hi == 0x80:
            cmd.append("Configuration command")
            par += ["Internal data register", "FIFO mode", f"Frequency: {(315, 433, 868, 915)[lo >> 4 & 3]}MHz",
                    f"Capacitance: {8.5 + (lo & 15) / 2:.1f}pF"]
        elif hi == 0xC0:
            cmd += ["Low battery detector command",
                    f"Clock output: {('1', '1.25', '1.66', '2', '2.5', '3.33', '5', '10')[lo >> 5]}MHz",
                    f"Low battery voltage: {(225 + 10 * (lo & 15)) / 100:.2f}V"]
        elif hi == 0x82:
            cmd.append("Power management")
            par += [n for k, n in enumerate(power) if lo >> (7 - k) & 1]
        elif hi == 0xCA:
            cmd += ["FIFO and reset command", f"FIFO trigger level: {lo >> 4}", "Synchron length: two bytes",
                    "FIFO fill: After synchron pattern", "Reset mode: non-sensitive"]
        elif hi == 0xB8:
            cmd += ["Transmitter register command", f"Data: {lo}"]
    return {"cmd": cmd, "params": par, "return": ret}


def check(state, bench, txns, replies, tmp):
    rec, start = bench.rec, bench.setup_done
    for n in ("sel", "sck", "sdi"):
        if not rec.level_at("drv_" + n, start) or any(not v for c, v in rec.changes["drv_" + n] if c >= start):
            raise Fail(f"{dict(sel='nSEL (P0)', sck='SCK (P1)', sdi='SDI (P2)')[n]} is not driven from setup on")
    if any(v for _, v in rec.changes["drv_sdo"]):
        raise Fail("the chip drives SDO (P3), which is an output of the device")
    if not rec.level_at("sel", start) or rec.level_at("sck", start):
        raise Fail("nSEL must be high and SCK low when setup returns")
    fr = frames(rec, start)
    if len(fr) != len(txns):
        raise Fail(f"nSEL was low {len(fr)} times, expected {len(txns)}")
    for i, ((fall, rise), t) in enumerate(zip(fr, txns)):
        check_frame(i, rec, fall, rise, t)
        if i:
            need(fall - fr[i - 1][1], T_SHI, f"txn {i}: nSEL high before the frame (tSHI)", fall)
    if len(replies) != len(txns):
        raise Fail(f"transact returned {len(replies)} results for {len(txns)} transactions")
    for i, want in expected_replies().items():
        if replies[i] != want:
            raise Fail(f"txn {i} ({txns[i]['op']}): transact returned {replies[i]!r}, expected {want} ({want:04X}h)")
    got, want = readback(rec, start, tmp), expected_text(txns)
    for k in want:
        if got[k] != want[k]:
            raise Fail(f"the independent decoder read {got[k]}, expected {want[k]}")


# ---------------------------------------------------------------- selftest

class FakeBench:
    def __init__(self):
        self.rec = Recorder([])
        self.nets, self.devices = {}, []
        self.setup_done, self.cycle = 20, 0
        self.lv, self.oe, self.ext = [1, 0, 0, 0], [True, True, True, False], 0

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

    def step(self, sel, sck, sdi, n=1):
        self.lv[:3] = [sel, sck, sdi]
        for _ in range(n):
            for d in self.devices:
                d(self, self.cycle)
            self.rec.log(self.cycle, **{k: f(self) for k, f in self.nets.items()})
            self.cycle += 1


GOOD = dict(lo=15, hi=15, ss=8, sh=8, shi=30, late=0, early=False, nbits=16, invert=None, skip=None, lsb=False, idle=0,
            off=None, sdo_oe=False, fifo_lo=None, hold=False)


def run_fake(txns, **kw):
    """late: clocks from the falling SCK edge to the SDI change. early: every second bit is a copy of the one before it.
    hold: SDI takes the next bit one clock after the rising edge."""
    k = dict(GOOD, **kw)
    fb = FakeBench()
    dev = attach(fb)
    fb.oe[3] = k["sdo_oe"]
    fb.step(1, 0, 0, 40)
    out = []
    for i, t in enumerate(txns):
        if i == k["skip"]:
            out.append(expected_replies().get(i))
            continue
        if i == 3 and k["off"] is not None:
            fb.oe[k["off"]] = False
        w = word(t) ^ (1 << k["invert"][1] if k["invert"] and k["invert"][0] == i else 0)
        bits = [w >> (15 - n) & 1 for n in range(16)] + [0] * 4
        if k["lsb"]:
            bits = bits[15::-1] + [0] * 4
        lo = k["fifo_lo"] if k["fifo_lo"] and t["op"] == "fifo_read" else k["lo"]
        got, last = [], bits[0]
        fb.step(0, k["idle"], bits[0], k["ss"])
        for n in range(k["nbits"]):
            if n:
                fb.step(0, 0, last, k["late"])
                fb.step(0, 0, bits[n], lo - k["late"])
            fb.step(0, 1, bits[n], 1)
            seen = fb.ext
            last = bits[n + 1] if k["hold"] and n < 15 else bits[n]
            fb.step(0, 1, last, k["hi"] - 1)
            got.append(got[-1] if k["early"] and got and n % 2 else seen)
        fb.step(0, 0, last, k["sh"])
        v = int("".join(map(str, got[:16])), 2)
        out.append(v & 255 if t["op"] == "fifo_read" else v)
        fb.step(1, 0, 0, k["shi"])
    fb.step(1, 0, 0, 200)
    return fb, dev, out


def verdict_of(txns, reply=None, **kw):
    fb, dev, replies = run_fake(txns, **kw)
    if reply:
        replies = reply(replies)
    with tempfile.TemporaryDirectory() as d:
        try:
            check(dev, fb, txns, replies, d)
            return "accepted", None
        except Fail as e:
            return "rejected", str(e)


def selftest():
    txns = transactions(random.Random(7))
    fast = dict(lo=2, hi=2, ss=1, sh=1, shi=2, fifo_lo=22)
    cases = [
        ("normal waveform, 2 MHz", {}, "accepted"),
        ("legal minimums: SCK high 2, low 2, tSS 1, tSH 1, nSEL high 2, FIFO read period 24", fast, "accepted"),
        ("legal: SDI changes one clock before the rising edge", dict(late=14), "accepted"),
        ("legal: SDI changes one clock after the rising edge", dict(hold=True), "accepted"),
        ("legal: 30 kHz", dict(lo=1000, hi=1000), "accepted"),
        ("SCK high 1", dict(fast, hi=1, fifo_lo=23), "rejected"),
        ("SCK low 1", dict(fast, lo=1, fifo_lo=22), "rejected"),
        ("FIFO read at period 23", dict(fast, fifo_lo=21), "rejected"),
        ("nSEL high 1 between frames", dict(shi=1), "rejected"),
        ("SDI changes with the rising edge", dict(late=15), "rejected"),
        ("SCK high when nSEL falls", dict(idle=1), "rejected"),
        ("15 clock pulses", dict(nbits=15), "rejected"),
        ("17 clock pulses", dict(nbits=17), "rejected"),
        ("one command bit inverted", dict(invert=(2, 3)), "rejected"),
        ("least significant bit first", dict(lsb=True), "rejected"),
        ("one transaction missing", dict(skip=6), "rejected"),
        ("SDI released during the run", dict(off=SDI), "rejected"),
        ("chip drives SDO", dict(sdo_oe=True), "rejected"),
        ("SDO sampled a bit early", dict(early=True), "rejected"),
        ("wrong FIFO byte returned", dict(reply=lambda r: r[:7] + [r[7] ^ 1] + r[8:]), "rejected"),
        ("wrong status returned", dict(reply=lambda r: r[:5] + [r[5] ^ 16] + r[6:]), "rejected"),
        ("status returned as None", dict(reply=lambda r: [None] + r[1:]), "rejected"),
    ]
    ok = True
    for name, kw, want in cases:
        verdict, why = verdict_of(txns, **kw)
        print(f"{name} -> {verdict}" + (f": {why}" if why else ""))
        ok &= verdict == want
    # the decoder on its own notices one inverted bit
    a, b = (run_fake(txns, **kw)[0] for kw in ({}, dict(invert=(10, 0))))
    with tempfile.TemporaryDirectory() as d:
        ra, rb = (readback(x.rec, x.setup_done, d) for x in (a, b))
    print("decoder alone:", ra["cmd"][-1], "|", rb["cmd"][-1], "|", ra["return"])
    ok &= ra == expected_text(txns) and rb["cmd"][-1] == f"Data: {word(txns[10]) & 255 ^ 1}"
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
