"""Blind round, protocol st7735: Sitronix ST7735S, 4-line serial write (command/data), chip is the controller.

Spec: Sitronix ST7735S datasheet V1.1 (2011-11-21), section 8.4 "4-line Serial Interface" (write timing, p.36),
and section 10.1.12 / 8.x for the 120 ms wait after SLPOUT (0x11). Pins: P0 CSX, P1 SCL, P2 SDA (MOSI), P3 D/CX.
Clock 60 MHz: 1 clock = 16.67 ns.
"""
import random
import sys
import tempfile
from pathlib import Path

from harness import F_CLK, Fail
from lyrebird.trace import Recorder, sigrok, write_vcd  # noqa: E402

MAX_CLKS = 9_000_000
TAIL = 2000
NS = F_CLK / 1e9            # clocks per ns
CSS = 3                     # TCSS 45 ns -> at least 3 clocks (50 ns)
CSH = 3                     # TCSH 45 ns -> CSX high at least 3 clocks after the last SCL edge
CHW = 3                     # TCHW 40 ns -> CSX high at least 3 clocks between transfers
SCYC = 4                    # TSCYCW 66 ns -> SCL rise-to-rise at least 4 clocks (66.7 ns)
SLP_WAIT = 7_200_000        # 120 ms in clocks
CS, SCK, SDA, DC = 0, 1, 2, 3
NETS = ["cs", "clk", "mosi", "dc"]
HALF = 8                    # SCL half period in clocks in the selftest waveform (SCL period 16 clocks)


def transactions(rng):
    return [
        {"cmd": 0x11, "data": []},                                   # SLEEP OUT: 120 ms before next command
        {"cmd": 0x3A, "data": [rng.choice([0x03, 0x05, 0x06])]},     # COLMOD pixel format
        {"cmd": 0x36, "data": [rng.randrange(256)]},                 # MADCTL
        {"cmd": 0x2A, "data": [rng.randrange(256) for _ in range(4)]},  # CASET
        {"cmd": 0x29, "data": []},                                   # DISPLAY ON
    ]


def attach(bench):
    names = {"cs": CS, "clk": SCK, "mosi": SDA, "dc": DC}
    for n in NETS:
        bench.add_net(n, lambda b, p=names[n]: b.pin(p))
    for n in NETS:
        bench.add_net("drv_" + n, lambda b, p=names[n]: int(b.driven(p)))
    return None


def transfers(rec, start):
    """(fall, rise) of each chip-select low interval after start."""
    out, fall = [], None
    for c, v in rec.changes["cs"]:
        if c < start:
            continue
        if v == 0 and fall is None:
            fall = c
        elif v == 1 and fall is not None:
            out.append((fall, c))
            fall = None
    if fall is not None:
        raise Fail("chip select still low at the end of the run")
    return out


def latched_view(rec, start):
    """Copy of the trace where D/CX takes the level it had at the last SCL rising edge, held until the next one.
    The display samples D/CX on rising SCL only, so this is the spec-level view a decoder should see."""
    out = Recorder(NETS)
    rises = [c for c, v in rec.changes["clk"] if v == 1]
    times = sorted({c for n in NETS for c, _ in rec.changes[n]} | {start - 1, rec.end - 1})
    j, dc_held = 0, rec.level_at("dc", start - 1)
    for t in times:
        if t < start - 1:
            continue
        while j < len(rises) and rises[j] <= t:
            dc_held = rec.level_at("dc", rises[j])
            j += 1
        out.log(t, cs=rec.level_at("cs", t), clk=rec.level_at("clk", t),
                mosi=rec.level_at("mosi", t), dc=dc_held)
    out.end = rec.end
    return out


def check(state, bench, txns, replies, tmp):
    rec, start = bench.rec, bench.setup_done
    if rec.level_at("cs", start - 1) != 1 or rec.level_at("clk", start - 1) != 0:
        raise Fail("chip select must be high and SCL low when setup() returns")
    tr = transfers(rec, start)
    if len(tr) != len(txns):
        raise Fail(f"expected {len(txns)} chip-select transfers, saw {len(tr)}")
    clk = [(c, v) for c, v in rec.changes["clk"] if c >= start]
    mosi = [c for c, _ in rec.changes["mosi"] if c >= start]
    dc = [c for c, _ in rec.changes["dc"] if c >= start]
    for n in ("cs", "clk", "mosi", "dc"):
        if rec.level_at("drv_" + n, start) != 1 or any(v == 0 for c, v in rec.changes["drv_" + n] if c >= start):
            raise Fail(f"pin {n} not driven from setup() on")
    for i, ((fall, rise), t) in enumerate(zip(tr, txns)):
        inside = [(c, v) for c, v in clk if fall < c < rise]
        rises = [c for c, v in inside if v == 1]
        falls = [c for c, v in inside if v == 0]
        nbits = 8 * (1 + len(t["data"]))
        if len(rises) != nbits or len(falls) != nbits:
            raise Fail(f"transfer {i + 1} clocked {len(rises)} bits, expected {nbits}")
        if [v for _, v in inside] != [1, 0] * nbits:
            raise Fail(f"transfer {i + 1} SCL did not alternate high and low")
        if rises[0] - fall < CSS:
            raise Fail(f"transfer {i + 1}: chip select to first SCL edge {rises[0] - fall} clocks, expected at least {CSS} (45 ns)")
        if rise - rises[-1] < CSH:
            raise Fail(f"transfer {i + 1}: last SCL rising edge to chip select high {rise - rises[-1]} clocks, expected at least {CSH} (45 ns)")
        for a, b in zip(rises, rises[1:]):
            if b - a < SCYC:
                raise Fail(f"transfer {i + 1}: SCL cycle {b - a} clocks, expected at least {SCYC} (66 ns)")
        rset = set(rises)
        for name, changes in (("SDA", mosi), ("D/CX", dc)):
            for c in changes:
                if fall < c < rise and c in rset:
                    raise Fail(f"{name} changed on a rising SCL edge in transfer {i + 1}")
        if i + 1 < len(tr):
            gap = tr[i + 1][0] - rise
            if gap < CHW:
                raise Fail(f"chip select high for {gap} clocks between transfers {i + 1} and {i + 2}, expected at least {CHW} (40 ns)")
            if t["cmd"] == 0x11 and gap < SLP_WAIT:
                raise Fail(f"after SLEEP OUT the next command came after {gap} clocks, expected at least {SLP_WAIT} (120 ms)")
    if rec.level_at("cs", rec.end) != 1:
        raise Fail("chip select not high at the end of the run")
    if rec.level_at("clk", rec.end):
        raise Fail("SCL not low at the end of the run")
    vcd = tmp / "st.vcd"
    write_vcd(vcd, latched_view(rec, start), NETS, f_clk=F_CLK, real=True, start=start - 1)
    chan = "cs=cs:clk=clk:mosi=mosi:dc=dc"
    want_cmd = [f"{t['cmd']:02X}" for t in txns]
    want_data = [f"{d:02X}" for t in txns for d in t["data"]]
    got_cmd = [t for _, t in sigrok(vcd, f"st7735:{chan}", "st7735=command", downsample=1)]
    got_data = [t for _, t in sigrok(vcd, f"st7735:{chan}", "st7735=data", downsample=1)]
    if got_cmd != want_cmd:
        raise Fail(f"command bytes read {got_cmd}, expected {want_cmd}")
    if got_data != want_data:
        raise Fail(f"data bytes read {got_data}, expected {want_data}")


# ---------------------------------------------------------------- selftest

class FakeBench:
    def __init__(self):
        self.rec = Recorder([])
        self.nets = {}
        self.setup_done = None
        self.devices = []
        self.cycle = 0
        self.levels = [0] * 8
        self.off_pin = None
        self.off_from = None

    def pin(self, p):
        return self.levels[p] if p < 4 else 0

    def driven(self, p):
        return not (p == self.off_pin and self.off_from is not None and self.cycle >= self.off_from)

    def add_net(self, name, fn):
        self.nets[name] = fn
        self.rec.names.append(name)
        self.rec.changes[name] = []
        self.rec._last[name] = None

    def clk(self, levels, n):
        """Hold constant ``levels`` (cs, scl, sda, dc) for n clocks; logs only at the ends."""
        self.levels = list(levels) + [0] * 4
        self.rec.log(self.cycle, **{k: f(self) for k, f in self.nets.items()})
        self.cycle += n
        self.rec.log(self.cycle - 1, **{k: f(self) for k, f in self.nets.items()})


def wave(txns, *, flip=None, drop=None, lead=8, slp_gap=SLP_WAIT + 8, dc_on_fall=False,
         csh_early=False, undriven=False, min_timing=False):
    """min_timing=True: every timing at the judge minimum (CSS 3, SCL half period 2 so SCYC 4, last SCL high 2 then CSX
    high after 1 low clock so CSH 3)."""
    half = 2 if min_timing else HALF
    if min_timing:
        lead = 3
    """Chip waveform from the spec. flip=(byte_no, bit): one payload bit inverted on SDA.
    drop=i: transaction i not sent. lead: clocks from CSX low to the first SCL rise minus 8 (8 = correct).
    dc_on_fall=True: D/CX changes in the same clock as the SCL fall (legal: sampled on rising SCL only).
    csh_early=True: first transaction's last SCL high phase is 1 clock, CSX rises 2 clocks after the last rise.
    undriven=True: SDA output stops being driven partway through the run."""
    fb = FakeBench()
    attach(fb)
    fb.clk([1, 0, 0, 0], 8)
    fb.setup_done = fb.cycle
    if undriven:
        fb.off_pin, fb.off_from = SDA, fb.cycle + 400
    bytes_seen = 0
    prev_dc = 0
    sent =[t for i, t in enumerate(txns) if i != drop]
    for ti, t in enumerate(sent):
        bl = [(t["cmd"], 0)] + [(d, 1) for d in t["data"]]
        first = True
        early = csh_early and ti == 0
        for bi, (byte, dcv) in enumerate(bl):
            for b in range(8):
                m = (byte >> (7 - b)) & 1
                if flip is not None and flip[0] == bytes_seen and flip[1] == b:
                    m ^= 1
                low = lead if (first and b == 0) else half
                if b == 0:
                    if not dc_on_fall and not first and dcv != prev_dc:
                        # SCL falls (completing the previous byte) before D/CX changes
                        fb.clk([0, 0, m, prev_dc], 1)
                        low -= 1
                    prev_dc = dcv
                last_bit = (early or min_timing) and bi == len(bl) - 1 and b == 7
                fb.clk([0, 0, m, dcv], low)
                fb.clk([0, 1, m, dcv], (2 if min_timing else 1) if last_bit else half)
                first = False
            bytes_seen += 1
        fb.clk([0, 0, 0, dcv], 1 if (early or min_timing) else 4)   # SCL low after the last edge (D/CX held), then CSX high
        gap = slp_gap if t["cmd"] == 0x11 else (3 if min_timing else 8)
        fb.clk([1, 0, 0, 0], gap)
    fb.clk([1, 0, 0, 0], TAIL)
    return fb


def run_case(txns, **kw):
    fb = wave(txns, **kw)
    with tempfile.TemporaryDirectory() as d:
        try:
            check(None, fb, txns, None, Path(d))
            return "accepted", None
        except Fail as e:
            return "rejected", str(e)


def selftest():
    rng = random.Random(5)
    txns = transactions(rng)
    assert len(txns) >= 3 and len({repr(t) for t in txns}) == len(txns)
    cases = [
        ("spec waveform", {}, "accepted"),
        ("legal: D/CX changes with the SCL falling edge", dict(dc_on_fall=True), "accepted"),
        ("payload bit flipped (CASET byte 2, bit 3)", dict(flip=(4, 3)), "rejected"),
        ("missing transaction (MADCTL not sent)", dict(drop=2), "rejected"),
        ("chip select to first SCL edge 2 clocks (33 ns)", dict(lead=2), "rejected"),
        ("SLEEP OUT followed by 117 ms", dict(slp_gap=SLP_WAIT - 300_000), "rejected"),
        ("CSX high 2 clocks after the last SCL rising edge (33 ns)", dict(csh_early=True), "rejected"),
        ("SDA undriven after setup()", dict(undriven=True), "rejected"),
        ("legal: every timing at the judge minimum (CSS 3, SCYC 4, CSH 3, CHW 3)", dict(min_timing=True), "accepted"),
    ]
    ok = True
    for name, kw, want in cases:
        verdict, why = run_case(txns, **kw)
        print(f"{name} -> {verdict}" + (f": {why}" if why else ""))
        ok &= verdict == want
    if not ok:
        raise SystemExit("selftest: unexpected verdict")
    print("selftest passed")


if __name__ == "__main__":
    selftest()
