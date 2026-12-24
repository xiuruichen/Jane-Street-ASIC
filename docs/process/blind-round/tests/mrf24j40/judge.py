"""Blind round, protocol mrf24j40: Microchip MRF24J40 IEEE 802.15.4 transceiver, SPI register access. Chip is the master.

Spec: Microchip MRF24J40 datasheet DS39776C: SPI port 2.13, short addresses 2.14.1 (Fig. 2-7, 2-8), long addresses 2.14.2
(Fig. 2-9, 2-10), timing Table 5-5 (p. 143). Pins: P0 CS, P1 SCK, P2 SDI, P3 SDO (from the device). Clock 60 MHz: 16.67 ns.
"""
import random
import tempfile
from pathlib import Path

from harness import Fail
from lyrebird.trace import Recorder, sigrok, write_vcd

MAX_CLKS = 3_000_000           # 50 ms
TAIL = 2000
SEL, SCK, SDI, SDO = 0, 1, 2, 3

# Table 5-5, in clocks, rounded up
T_SS = 3                       # 70: 50 ns
T_CH = T_CL = 3                # 71, 72: 50 ns
T_DH = 2                       # 74: 25 ns
T_DOV = 3                      # 80, 82: 50 ns; the model's SDO changes this long after the edge
T_SH = 3                       # 83: 50 ns

SADRL, RXFLUSH, TXNCON, INTSTAT, RFCON0 = 0x03, 0x0D, 0x1B, 0x31, 0x200
AIR = {}                       # contents of INTSTAT and of the receive FIFO, drawn with the transactions

SPI = "spi:clk=sck:mosi=sdi:miso=sdo:cs=sel,mrf24j40"
CLASSES = ("sread", "swrite", "lread", "lwrite", "tx-frame", "rx-frame", "warning")


def transactions(rng):
    AIR["int"] = rng.randrange(256) | 0x08                      # RXIF is set
    AIR["fifo"] = [rng.randrange(256) for _ in range(0x90)]
    rx = sorted(rng.sample(range(0x300, 0x390), 3))
    for a, v in zip(rx, rng.sample(range(256), 3)):
        AIR["fifo"][a - 0x300] = v                              # three different bytes
    tx = zip(sorted(rng.sample(range(0x80), 3)), rng.sample(range(256), 3))
    return [
        {"op": "write_short", "address": SADRL, "value": rng.randrange(256)},
        {"op": "write_long", "address": RFCON0, "value": rng.randrange(16) << 4 | 3},       # channel
        {"op": "read_short", "address": SADRL},
        *({"op": "write_long", "address": a, "value": v} for a, v in tx),
        {"op": "write_short", "address": TXNCON, "value": 1},                               # send
        {"op": "read_short", "address": INTSTAT},
        *({"op": "read_long", "address": a} for a in rx),
        {"op": "write_short", "address": RXFLUSH, "value": 1},
    ]


def wanted(t):
    """Bits the chip must send, None where the datasheet has X."""
    wr = int(t["op"].startswith("write"))
    data = [t["value"] >> i & 1 for i in range(7, -1, -1)] if wr else [None] * 8
    if t["op"].endswith("short"):
        return [0] + [t["address"] >> i & 1 for i in range(5, -1, -1)] + [wr] + data
    return [1] + [t["address"] >> i & 1 for i in range(9, -1, -1)] + [wr] + [None] * 4 + data


def expected_replies(txns):
    out, sadrl = {}, 0
    for i, t in enumerate(txns):
        if t["address"] == SADRL and t["op"] == "write_short":
            sadrl = t["value"]
        elif t["op"] == "read_short":
            out[i] = sadrl if t["address"] == SADRL else AIR["int"]
        elif t["op"] == "read_long":
            out[i] = AIR["fifo"][t["address"] - 0x300]
    return out


# ---------------------------------------------------------------- device model

class Mrf24j40:
    def __init__(self):
        self.sel, self.sck = 1, 0
        self.out, self.due = 0, []
        self.short, self.long = {INTSTAT: AIR["int"]}, {0x300 + i: v for i, v in enumerate(AIR["fifo"])}
        self.bits, self.data = [], 0

    def fall(self):
        """SDO after a falling SCK edge: a data bit of a read, otherwise low."""
        b, n = self.bits, len(self.bits)
        if n < 8 or (b[0] and n < 16):
            return 0
        head = 16 if b[0] else 8
        if n == head:
            if b[11] if b[0] else b[7]:
                self.data = 0
            elif b[0]:
                self.data = self.long.get(int("".join(map(str, b[1:11])), 2), 0)
            else:
                self.data = self.short.get(int("".join(map(str, b[1:7])), 2), 0)
        return self.data >> (7 - n + head) & 1 if n < head + 8 else 0

    def end(self):
        b, n = self.bits, len(self.bits)
        if n == 16 and not b[0]:
            a = int("".join(map(str, b[1:7])), 2)
            if b[7]:
                self.short[a] = int("".join(map(str, b[8:])), 2)
            elif a == INTSTAT:
                self.short[a] = 0
        elif n == 24 and b[0] and b[11]:
            self.long[int("".join(map(str, b[1:11])), 2)] = int("".join(map(str, b[16:])), 2)

    def __call__(self, b, c):
        while self.due and c >= self.due[0][0]:
            self.out = self.due.pop(0)[1]
        sel, sck = b.pin(SEL), b.pin(SCK)
        if self.sel and not sel:
            self.bits = []
        elif not sel and sck and not self.sck:
            self.bits.append(b.pin(SDI))
        elif not sel and self.sck and not sck:
            self.due.append((c + T_DOV, self.fall()))
        if sel and not self.sel:
            self.end()
            self.out, self.due = 0, []
        self.sel, self.sck = sel, sck
        b.set_in(SDO, self.out)


def attach(bench):
    dev = Mrf24j40()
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
        raise Fail("CS is still low at the end of the run")
    return out


def check_frame(i, rec, fall, rise, t):
    sck = [(c, v) for c, v in rec.changes["sck"] if fall <= c <= rise]
    if rec.level_at("sck", fall) or rec.level_at("sck", rise) or (sck and sck[0][0] == fall):
        raise Fail(f"txn {i}: SCK must be low when CS falls and when it rises")
    ups, downs = [c for c, v in sck if v], [c for c, v in sck if not v]
    bits = wanted(t)
    if len(ups) != len(bits):
        raise Fail(f"txn {i}: {len(ups)} SCK pulses while CS is low, expected {len(bits)}")
    need(ups[0] - fall, T_SS, f"txn {i}: CS falling to SCK rising (parameter 70)", fall)
    need(rise - downs[-1], T_SH, f"txn {i}: SCK falling to CS rising (parameter 83)", rise)
    for u, d in zip(ups, downs):
        need(d - u, T_CH, f"txn {i}: SCK high (parameter 71)", u)
    for d, u in zip(downs, ups[1:]):
        need(u - d, T_CL, f"txn {i}: SCK low (parameter 72)", d)
    moves = [c for c, _ in rec.changes["sdi"] if fall <= c <= rise]
    for k, (u, want) in enumerate(zip(ups, bits)):
        if want is None:
            continue
        for c in moves:
            if c == u:
                raise Fail(f"txn {i}: SDI changes together with the rising SCK edge at clock {c}")
            if u < c < u + T_DH:
                need(c - u, T_DH, f"txn {i}: SDI hold time after SCK rises (parameter 74)", u)
        if rec.level_at("sdi", u) != want:
            sent = "".join(str(rec.level_at("sdi", x)) for x in ups)
            raise Fail(f"txn {i} ({t['op']}): bit {k} on SDI is wrong: sent {sent}, expected "
                       + "".join("x" if b is None else str(b) for b in bits))


def readback(rec, start, tmp):
    vcd = Path(tmp) / "mrf24j40.vcd"
    write_vcd(vcd, rec, names=["sel", "sck", "sdi", "sdo"], real=True, start=start)
    return {k: [x for _, x in sigrok(vcd, SPI, f"mrf24j40={k}")] for k in CLASSES}


def expected_text(txns):
    out = {k: [] for k in CLASSES}
    names = {SADRL: "SADRL", TXNCON: "TXNCON", INTSTAT: "INTSTAT", RXFLUSH: "RXFLUSH", RFCON0: "RFCON0"}
    replies = expected_replies(txns)
    for i, t in enumerate(txns):
        a, v = t["address"], t.get("value", replies.get(i))
        if t["op"].endswith("short"):
            out["swrite" if "value" in t else "sread"].append(f"{names[a]}: {v:#x}")
        else:
            name = names[a] if a == RFCON0 else f"{'RX' if a >= 0x300 else 'TX'}:{a:#x}"
            out["lwrite" if "value" in t else "lread"].append(f"{name}: {v:#x}")
    tx = [f"{t['value']:02X}" for t in txns if t["op"] == "write_long" and t["address"] < 0x80]
    rx = [f"{replies[i]:02X}" for i, t in enumerate(txns) if t["op"] == "read_long"]
    out["tx-frame"], out["rx-frame"] = ["TX frame: " + " ".join(tx)], ["RX frame: " + " ".join(rx)]
    return out


def check(state, bench, txns, replies, tmp):
    rec, start = bench.rec, bench.setup_done
    for n in ("sel", "sck", "sdi"):
        if not rec.level_at("drv_" + n, start) or any(not v for c, v in rec.changes["drv_" + n] if c >= start):
            raise Fail(f"{dict(sel='CS (P0)', sck='SCK (P1)', sdi='SDI (P2)')[n]} is not driven from setup on")
    if any(v for _, v in rec.changes["drv_sdo"]):
        raise Fail("the chip drives SDO (P3), which is an output of the device")
    if not rec.level_at("sel", start) or rec.level_at("sck", start):
        raise Fail("CS must be high and SCK low when setup returns")
    fr = frames(rec, start)
    if len(fr) != len(txns):
        raise Fail(f"CS was low {len(fr)} times, expected {len(txns)}")
    for i, ((fall, rise), t) in enumerate(zip(fr, txns)):
        check_frame(i, rec, fall, rise, t)
    if len(replies) != len(txns):
        raise Fail(f"transact returned {len(replies)} results for {len(txns)} transactions")
    for i, want in expected_replies(txns).items():
        if replies[i] != want:
            raise Fail(f"txn {i} ({txns[i]['op']}): transact returned {replies[i]!r}, expected {want} ({want:02X}h)")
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


GOOD = dict(lo=15, hi=15, ss=8, sh=8, shi=30, late=0, early=0, extra=0, invert=None, skip=None, lsb=False, idle=0, off=None,
            sdo_oe=False, hold=None, x=0)


def run_fake(txns, **kw):
    """late: clocks from the falling SCK edge to the SDI change. hold: SDI takes the next bit this long after the rising
    edge. early: SDO is sampled this many clocks before the end of SCK low. x: level sent where the datasheet has X."""
    k = dict(GOOD, **kw)
    fb = FakeBench()
    dev = attach(fb)
    fb.oe[3] = k["sdo_oe"]
    fb.step(1, 0, 0, 40)
    out = []
    for i, t in enumerate(txns):
        if i == k["skip"]:
            out.append(expected_replies(txns).get(i))
            continue
        if i == 3 and k["off"] is not None:
            fb.oe[k["off"]] = False
        bits = [k["x"] if b is None else b for b in wanted(t)]
        if k["invert"] and k["invert"][0] == i:
            bits[k["invert"][1]] ^= 1
        if k["lsb"] and "value" in t:
            bits[-8:] = bits[:-9:-1]
        bits += [0] * k["extra"] if k["extra"] >= 0 else []
        bits = bits[:k["extra"]] if k["extra"] < 0 else bits
        got, last = [], bits[0]
        fb.step(0, k["idle"], bits[0], k["ss"])
        for n, b in enumerate(bits):
            if n:
                fb.step(0, 0, last, k["late"])
                fb.step(0, 0, b, k["lo"] - k["late"] - k["early"])
                seen = fb.ext
                fb.step(0, 0, b, k["early"])
            hold = k["hold"] or k["hi"]
            fb.step(0, 1, b, 1)
            got.append(seen if k["early"] and n else fb.ext)
            fb.step(0, 1, b, hold - 1)
            last = bits[n + 1] if k["hold"] and n + 1 < len(bits) else b
            fb.step(0, 1, last, k["hi"] - hold)
        fb.step(0, 0, last, k["sh"])
        out.append(int("".join(map(str, got[-8:])), 2))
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
    fast = dict(lo=3, hi=3, ss=3, sh=3, shi=1)
    cases = [
        ("normal waveform, 2 MHz", {}, "accepted"),
        ("legal minimums: SCK high 3, low 3 (10 MHz), CS set-up 3, CS hold 3, CS high 1", fast, "accepted"),
        ("legal: SDI changes one clock before the rising edge", dict(late=14), "accepted"),
        ("legal minimum hold: SDI changes two clocks after the rising edge", dict(hold=2), "accepted"),
        ("legal: SDI high in the bits that have no meaning", dict(x=1), "accepted"),
        ("legal: 30 kHz", dict(lo=1000, hi=1000), "accepted"),
        ("SCK high 2", dict(fast, hi=2), "rejected"),
        ("SCK low 2", dict(fast, lo=2), "rejected"),
        ("CS set-up 2", dict(ss=2), "rejected"),
        ("CS hold 2", dict(sh=2), "rejected"),
        ("SDI hold 1", dict(hold=1), "rejected"),
        ("SDI changes with the rising edge", dict(late=15), "rejected"),
        ("SCK high when CS falls", dict(idle=1), "rejected"),
        ("one clock pulse missing", dict(extra=-1), "rejected"),
        ("one clock pulse too many", dict(extra=1), "rejected"),
        ("one address bit inverted", dict(invert=(4, 9)), "rejected"),
        ("read bit sent as write", dict(invert=(2, 7)), "rejected"),
        ("data byte least significant bit first", dict(lsb=True), "rejected"),
        ("one transaction missing", dict(skip=8), "rejected"),
        ("SDI released during the run", dict(off=SDI), "rejected"),
        ("chip drives SDO", dict(sdo_oe=True), "rejected"),
        ("SDO sampled before it is valid", dict(early=13), "rejected"),
        ("wrong register value returned", dict(reply=lambda r: r[:7] + [r[7] ^ 1] + r[8:]), "rejected"),
        ("wrong FIFO byte returned", dict(reply=lambda r: r[:9] + [r[9] ^ 128] + r[10:]), "rejected"),
    ]
    ok = True
    for name, kw, want in cases:
        verdict, why = verdict_of(txns, **kw)
        print(f"{name} -> {verdict}" + (f": {why}" if why else ""))
        ok &= verdict == want
    # the decoder on its own notices one inverted bit
    a, b = (run_fake(txns, **kw)[0] for kw in ({}, dict(invert=(4, 23))))
    with tempfile.TemporaryDirectory() as d:
        ra, rb = (readback(x.rec, x.setup_done, d) for x in (a, b))
    print("decoder alone:", ra, "|", rb["tx-frame"])
    ok &= ra == expected_text(txns) and rb["tx-frame"] != ra["tx-frame"]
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
