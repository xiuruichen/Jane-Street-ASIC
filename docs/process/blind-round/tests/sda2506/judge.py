"""Blind round, protocol sda2506: Siemens SDA 2506-5, 1-Kbit E2PROM (128 x 8), 3-line serial interface, chip is the host.

Spec: Siemens SDA 2506-5 datasheet (06.94): Circuit Description (Data transfer and chip control, Read, Reprogram,
Reset, Total erase), Pin definitions, Characteristics (clock pulse timing, erase/write time 10-20 ms).
Pins: P0 CE (chip enable, active low for readout and programming), P1 CLK (phi), P2 D (bidirectional, open drain).
Clock 60 MHz: 2.5 us = 150 clocks, 5 us = 300 clocks, 10 ms = 600000 clocks, 20 ms = 1200000 clocks.
"""
import random
import re
import tempfile
from pathlib import Path

from harness import Fail
from lyrebird.trace import Recorder, sigrok, write_vcd

MAX_CLKS = 4_000_000
TAIL = 10_000
CE, CK, D = 0, 1, 2
INIT = [(a * 167 + 29) & 0xFF for a in range(128)]   # preset contents, all different (choice; not known to the author)
T_CE = 300                   # 5 us, CE edge to CLK edge
T_DATA = 150                 # 2.5 us, D edge to CE edge and to CLK falling edge
HI_MIN, HI_MAX = 150, 3600   # CLK high 2.5 to 60 us
LO_MIN = 300                 # CLK low 5 us
PROG_MIN, PROG_MAX = 600_000, 1_200_000   # erase or write 10 to 20 ms
DECODER = "sda2506:clk=ck:d=dwire:ce=ce"


def transactions(rng):
    a = rng.randrange(128)
    b = rng.randrange(128)
    while b == a:
        b = rng.randrange(128)
    c = rng.choice([x for x in range(128) if x not in (a, b) and INIT[x] != 0xFF])
    d = rng.choice([x for x in range(255) if x != INIT[c]])                    # 0..254, so the write is visible against erase (FF)
    return [
        {"op": "write", "index": a, "value": d},
        {"op": "read", "index": a},
        {"op": "erase", "index": b},
        {"op": "read", "index": b},
        {"op": "read", "index": c},
    ]


def addr_bits(a):
    return [(a >> k) & 1 for k in range(7)]


def expected(txns):
    """Segments in order: (txn index, kind, expected control bits, D level at CE fall). Also expected read values."""
    segs, want, mem = [], {}, {}
    for i, t in enumerate(txns):
        a = t["index"]
        if t["op"] == "write":
            d = t["value"]
            segs.append((i, "prog", [(d >> k) & 1 for k in range(8)] + addr_bits(a) + [1], 1))
            segs.append((i, "prog", [], 0))
            mem[a] = d
        elif t["op"] == "erase":
            segs.append((i, "prog", addr_bits(a) + [1], 1))
            mem[a] = 0xFF
        else:
            segs.append((i, "read", addr_bits(a) + [0], None))
            want[i] = mem.get(a, INIT[a])
    return segs, want


def level_at(times, levels, c):
    import bisect
    i = bisect.bisect_right(times, c) - 1
    return levels[i] if i >= 0 else 0


class Eeprom:
    """SDA 2506-5 model. CE high: bits are shifted in on CLK falling edges. CE falls: 8 bits with CB=0 start a readout,
    8 bits with CB=1 or 16 bits with CB=1 start a reprogram (D=1 erase, D=0 write). A reprogram runs from the CLK start
    pulse until CE rises. Erase and write set/clear bits as the datasheet describes; write without a new entry uses the
    word entered before the erase."""

    def __init__(self):
        self.mem = list(INIT)
        self.phase = "in"
        self.sr = []
        self.pend = None
        self.prog = None
        self.dout = 1
        self.k = 0
        self.data = 0
        self.pce = 1
        self.pck = 0

    def __call__(self, b, c):
        ce, ck = b.pin(CE), b.pin(CK)
        dchip = b.pin(D) if b.driven(D) else 1
        if ce and not self.pce:
            if self.phase == "prog" and self.prog[4]:
                op, addr, wd, from16, _ = self.prog
                if op == "erase":
                    self.mem[addr] = 0xFF
                    self.pend = (addr, wd) if from16 else None
                else:
                    self.mem[addr] &= wd
                    self.pend = None
            self.prog = None
            self.phase = "in"
            self.sr = []
            self.dout = 1
        if not ce and self.pce and self.phase == "in":
            self.decide(dchip)
        if ck == 0 and self.pck == 1:
            if self.phase == "in" and ce:
                if len(self.sr) < 16:
                    self.sr.append(dchip)
            elif self.phase == "out":
                self.dout = (self.data >> self.k) & 1 if self.k < 8 else 1
                self.k += 1
            elif self.phase == "prog" and not ce:
                op, addr, wd, f16, _ = self.prog
                self.prog = (op, addr, wd, f16, True)
        b.set_in(D, dchip & (self.dout if self.phase == "out" else 1))
        self.pce, self.pck = ce, ck

    def decide(self, d):
        n, s = len(self.sr), self.sr
        pend = self.pend if n == 0 else None
        self.pend = None
        if n == 8 and s[7] == 0:
            addr = sum(s[i] << i for i in range(7))
            self.phase, self.data, self.k = "out", self.mem[addr], 0
        elif n == 8 and s[7] == 1 and d == 1:
            addr = sum(s[i] << i for i in range(7))
            self.prog, self.phase = ("erase", addr, None, False, False), "prog"
        elif n == 16 and s[15] == 1:
            addr = sum(s[8 + i] << i for i in range(7))
            wd = sum(s[i] << i for i in range(8))
            self.prog, self.phase = ("erase" if d else "write", addr, wd, True, False), "prog"
        elif n == 0 and pend is not None:
            addr, wd = pend
            self.prog, self.phase = ("write" if d == 0 else "erase", addr, wd, False, False), "prog"
        else:
            self.phase = "in"


def attach(bench):
    dev = Eeprom()
    bench.add_net("ce", lambda b: b.pin(CE))
    bench.add_net("ck", lambda b: b.pin(CK))
    bench.add_net("dchip", lambda b: b.pin(D) if b.driven(D) else 1)
    bench.add_net("dwire", lambda b: (b.ext_uio >> D) & 1)
    bench.add_net("drv_d", lambda b: int(b.driven(D)))
    bench.add_net("drv_ce", lambda b: int(b.driven(CE)))
    bench.add_net("drv_ck", lambda b: int(b.driven(CK)))
    bench.devices.append(dev)
    return dev


def check(state, bench, txns, replies, tmp):
    rec, start = bench.rec, bench.setup_done
    ch = rec.changes

    def changes(name):
        return [(t, lv) for t, lv in ch[name] if t >= start]

    for name in ("drv_ce", "drv_ck"):
        if rec.level_at(name, start) != 1 or any(lv == 0 for _, lv in changes(name)):
            raise Fail(f"{name[4:].upper()} not driven by the chip from setup to end")
    if rec.level_at("ce", start) != 1 or rec.level_at("ck", start) != 0:
        raise Fail("CE must be high and CLK low at setup")
    ce_ch, ck_ch = changes("ce"), changes("ck")
    rises = [t for t, lv in ck_ch if lv == 1]
    falls = [t for t, lv in ck_ch if lv == 0]
    tf_list = [t for t, lv in ce_ch if lv == 0]
    tr_list = [t for t, lv in ce_ch if lv == 1]
    # CLK pulse widths
    for r in rises:
        f = next((x for x in falls if x > r), None)
        if f is not None and not (HI_MIN <= f - r <= HI_MAX):
            raise Fail(f"CLK high {f - r} clocks at {r}, allowed 150 to 3600 (2.5 to 60 us)")
    for f in falls:
        r = next((x for x in rises if x > f), None)
        if r is not None and r - f < LO_MIN:
            raise Fail(f"CLK low {r - f} clocks at {f}, minimum 300 (5 us)")
    # CE edge to CLK edge, 5 us either way
    for t, _ in ce_ch:
        for u in rises + falls:
            if abs(u - t) < T_CE:
                raise Fail(f"CLK edge at {u} within 5 us of CE edge at {t}")
    # chip-driven DATA edges: 2.5 us from CE edges and from CLK falling edges
    ce_edges = [t for t, _ in ce_ch]
    d_changes = []
    for t, lv in changes("dchip"):
        if rec.level_at("drv_d", t) == 1:
            d_changes.append(t)
            if any(abs(t - c) < T_DATA for c in ce_edges):
                raise Fail(f"DATA changed at {t} within 2.5 us of a CE edge")
            if any(abs(t - f) < T_DATA for f in falls):
                raise Fail(f"DATA changed at {t} within 2.5 us of a CLK falling edge")
    segs, want = expected(txns)
    if len(tf_list) != len(segs):
        raise Fail(f"{len(tf_list)} CE cycles sent, expected {len(segs)}")
    prev_rise = start
    for tf, (i, kind, bits, dval) in zip(tf_list, segs):
        tr = next((x for x in tr_list if x > tf), None)
        if tr is None:
            raise Fail("CE never returned high after an operation")
        ent = [f for f in falls if prev_rise < f < tf]
        for f in ent:
            if rec.level_at("drv_d", f) != 1:
                raise Fail(f"DATA not driven by the chip while entering the control word (CLK at {f})")
        got = [rec.level_at("dwire", f) for f in ent]
        if got != bits:
            raise Fail(f"txn {i}: control word bits {got}, expected {bits}")
        if kind == "prog":
            if rec.level_at("drv_d", tf) != 1 or rec.level_at("dwire", tf) != dval:
                raise Fail(f"txn {i}: DATA at CE fall is not {dval} (erase is 1, write is 0)")
            sf = next((x for x in falls if x > tf), None)
            if sf is None or sf >= tr:
                raise Fail(f"txn {i}: no start pulse after CE fall")
            if any(tf < t <= sf for t in d_changes):
                raise Fail(f"txn {i}: DATA changed before the start pulse falling edge")
            pulses = [x for x in falls if tf < x < tr]
            if len(pulses) != 1:
                raise Fail(f"txn {i}: {len(pulses)} CLK pulses during programming, expected 1 start pulse")
            ms = (tr - sf) / 60_000
            if not (PROG_MIN <= tr - sf <= PROG_MAX):
                raise Fail(f"txn {i}: programming {ms:.2f} ms, expected 10 to 20 ms")
        else:
            if any(tf < t < tr for t in d_changes):
                raise Fail(f"txn {i}: chip drove DATA during readout")
            pf = [x for x in falls if tf < x < tr]
            if len(pf) < 8:
                raise Fail(f"txn {i}: {len(pf)} CLK pulses in readout, expected at least 8")
            val = 0
            for k in range(8):
                r = next((x for x in rises if x > pf[k]), None)
                if r is None or r >= tr:
                    raise Fail(f"txn {i}: no CLK rise after readout pulse {k}")
                val |= rec.level_at("dwire", r) << k
        prev_rise = tr
    if len(replies) != len(txns):
        raise Fail(f"transact returned {len(replies)} results for {len(txns)} transactions")
    for i, v in want.items():
        if replies[i] != v:
            raise Fail(f"txn {i}: read returned {replies[i]}, expected {v}")
    # sigrok readback: the decoder's readout bytes (annotation text is two hex digits, no colon) must equal the
    # expected read values, in order. Decoder channels are clk, d, ce; the chip-side D line is the bus value (dwire).
    vcd = Path(tmp) / "sda.vcd"
    write_vcd(vcd, rec, names=["ck", "dwire", "ce"], real=True)
    got = [t for _, t in sigrok(vcd, DECODER, "sda2506=data", downsample=5) if re.fullmatch(r"[0-9A-F]{2}", t)]
    want_txt = ["%02X" % want[i] for i in sorted(want)]
    if got != want_txt:
        raise Fail(f"sigrok sda2506 decoder read bytes {got}, expected {want_txt}")


# ---------------------------------------------------------------- selftest

class FakeBench:
    def __init__(self, lists):
        self.rec = Recorder([])
        self.nets = {}
        self.devices = []
        self.setup_done = 200
        self.cycle = 0
        self.lists = lists          # keys CE, CK, D (chip level), "drv" (chip drives D)
        self.ext_uio = 0

    def _lv(self, key):
        t, lv = self.lists[key]
        return level_at(t, lv, self.cycle)

    def pin(self, p):
        if p == D:
            return self._lv(D) if self._lv("drv") else 0
        return self._lv(p)

    def driven(self, p):
        if p == D:
            return bool(self._lv("drv"))
        if p == CK and "nock" in self.lists:
            return not self._lv("nock")
        if p == CE and "noce" in self.lists:
            return not self._lv("noce")
        return True

    def set_in(self, p, v):
        self.ext_uio = (self.ext_uio & ~(1 << p)) | ((v & 1) << p)

    def add_net(self, name, fn):
        self.nets[name] = fn
        self.rec.names.append(name)
        self.rec.changes[name] = []
        self.rec._last[name] = None


class Script:
    def __init__(self):
        self.ev = {CE: [(0, 1)], CK: [(0, 0)], D: [(0, 0)], "drv": [(0, 0)]}

    def set(self, key, t, v):
        self.ev[key].append((t, v))

    def compile(self):
        out = {}
        for key, evs in self.ev.items():
            evs = sorted(enumerate(evs), key=lambda p: (p[1][0], p[0]))
            times, levels = [], []
            for _, (t, v) in evs:
                if levels and levels[-1] == v:
                    continue
                if times and times[-1] == t:
                    levels[-1] = v
                    continue
                times.append(t)
                levels.append(v)
            out[key] = (times, levels)
        return out


def build(txns, *, P=612_000, hi=200, lo=320, gap=320, startgap=300, undriven=False, flip=None, drop=None,
          undriven_ck=False, undriven_ce=False, dlead=160):
    """Scripted chip that follows the datasheet sequences. P is the programming time (CE low after start pulse)."""
    s = Script()
    step = hi + lo
    cur = 200
    for i, t in enumerate(txns):
        if i == drop:
            continue
        a = t["index"]
        ab = addr_bits(a)
        if t["op"] == "read":
            bits = ab + [0]
            segs = [("read", bits, None)]
        elif t["op"] == "erase":
            bits = ab + [1]
            if flip == i:
                bits[0] ^= 1
            segs = [("prog", bits, 1)]
        else:
            db = [(t["value"] >> k) & 1 for k in range(8)]
            if flip == i:
                db[0] ^= 1
            segs = [("prog", db + ab + [1], 1), ("prog", [], 0)]
        first = True
        for kind, bits, dval in segs:
            if bits:
                if not undriven:
                    s.set("drv", cur + 155, 1)
                R = cur + gap
                for b in bits:
                    s.set(D, R - dlead, b)
                    s.set(CK, R, 1)
                    s.set(CK, R + hi, 0)
                    R += step
                last_fall = R - lo
                tf = last_fall + 360
            else:
                tf = cur + 1000
            if kind == "read":
                s.set("drv", tf - 200, 0)
                s.set(CE, tf, 0)
                for k in range(9):
                    R = tf + 300 + step * k
                    s.set(CK, R, 1)
                    s.set(CK, R + hi, 0)
                lastf = tf + 300 + step * 8 + hi
                tr = lastf + 400
            else:
                s.set(D, tf - 200, dval)
                s.set(CE, tf, 0)
                sr = tf + startgap
                s.set(CK, sr, 1)
                s.set(CK, sr + hi, 0)
                tr = sr + hi + P
            s.set(CE, tr, 1)
            cur = tr
            first = False
    lists = s.compile()
    if undriven_ck:
        lists["nock"] = ([0], [1])
    if undriven_ce:
        lists["noce"] = ([0], [1])
    horizon = cur + 2000
    return lists, horizon


def run_fake(txns, reply_xor=0, **kw):
    lists, horizon = build(txns, **kw)
    fb = FakeBench(lists)
    tag = attach(fb)
    for c in range(horizon):
        fb.cycle = c
        for d in fb.devices:
            d(fb, c)
        fb.rec.log(c, **{n: f(fb) for n, f in fb.nets.items()})
    _, want = expected(txns)
    replies = [None] * len(txns)
    for i, v in want.items():
        replies[i] = v ^ reply_xor
    return fb, tag, replies


def selftest():
    rng = random.Random(7)
    full = transactions(rng)
    assert len(full) >= 3 and len({repr(t) for t in full}) == len(full)
    sel_w = [{"op": "write", "index": 21, "value": 0x5A}, {"op": "read", "index": 21}]
    sel_r = [{"op": "read", "index": 99}, {"op": "read", "index": 4}]
    sel_e = [{"op": "erase", "index": 37}, {"op": "read", "index": 37}]
    cases = [
        ("spec waveform: write (erase, then write) then read, 10.2 ms each", sel_w, {}, "accepted"),
        ("full transaction list of one seed", full, {}, "accepted"),
        ("two reads of preset bytes", sel_r, {}, "accepted"),
        ("second read not sent", sel_r, dict(drop=1), "rejected"),
        ("legal: slower CLK (high 250, low 350 clocks), erase then read", sel_e, dict(hi=250, lo=350), "accepted"),
        ("payload bit flipped (erase address bit 0)", sel_e, dict(flip=0), "rejected"),
        ("missing transaction (read not sent)", sel_e, dict(drop=1), "rejected"),
        ("wrong returned value (read returns value ^ 1)", sel_e, dict(reply_xor=1), "rejected"),
        ("timing violation (start pulse 100 clocks after CE fall)", sel_e, dict(startgap=100), "rejected"),
        ("programming 5 ms (below 10 ms)", sel_e, dict(P=300_000), "rejected"),
        ("DATA undriven during control word entry", sel_e, dict(undriven=True), "rejected"),
        ("write data bit 0 flipped", sel_w, dict(flip=0), "rejected"),
        ("CLK undriven by the chip (never driven)", sel_e, dict(undriven_ck=True), "rejected"),
        ("CE undriven by the chip (never driven)", sel_e, dict(undriven_ce=True), "rejected"),
    ]
    ok = True
    for name, txns, kw, want in cases:
        kw = dict(kw)
        reply_xor = kw.pop("reply_xor", 0)
        fb, tag, replies = run_fake(txns, reply_xor=reply_xor, **kw)
        try:
            check(tag, fb, txns, replies, Path(tempfile.mkdtemp()))
            verdict, why = "accepted", None
        except Fail as e:
            verdict, why = "rejected", str(e)
        print(f"{name} -> {verdict}" + (f": {why}" if why else ""))
        ok &= verdict == want
    if not ok:
        raise SystemExit("selftest: unexpected verdict")
    print("selftest passed")


if __name__ == "__main__":
    selftest()
