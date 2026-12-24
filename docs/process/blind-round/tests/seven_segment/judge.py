"""Blind round, protocol seven_segment: 7-segment display, 8 pins (a..g, dp), common cathode.

Spec: public hex encoding of the seven-segment display (no bus protocol): en.wikipedia.org/wiki/Seven-segment_display.
Pins: P0=a P1=b P2=c P3=d P4=e P5=f P6=g P7=dp. The chip drives all eight; a lit segment is pin high.
Decoder: sigrok seven_segment (default polarity common-cathode, dp channel present).
"""
import random
import sys
import tempfile
from pathlib import Path

from harness import F_CLK, Fail
from lyrebird.trace import Recorder, sigrok, write_vcd

MAX_CLKS = 3_000_000
TAIL = 2000
SEGNAMES = list("abcdefg")
NETS = SEGNAMES + ["dp"]
BLANK = " "
# segments lit for each character (standard seven-segment hex encoding)
SEGS = {"0": "abcdef", "1": "bc", "2": "abdeg", "3": "abcdg", "4": "bcfg", "5": "acdfg",
        "6": "acdefg", "7": "abc", "8": "abcdefg", "9": "abcdfg", "A": "abcefg", "B": "cdefg",
        "C": "adef", "D": "bcdeg", "E": "adefg", "F": "aefg"}
HOLD = 300  # clocks each state is held in the selftest waveform


def transactions(rng):
    out = []
    for n in (3, 4, 6):
        s = []
        while len(s) < n:
            c = rng.choice(sorted(SEGS))
            if not s or s[-1] != c:
                s.append(c)
        out.append({"digits": "".join(s), "dp": [rng.randrange(2) for _ in range(n)]})
    return out


def timeline(txns):
    """Display states in order: (char, dp). The display is blank at setup and after each transaction."""
    st = [(BLANK, 0)]
    for t in txns:
        for c, d in zip(t["digits"], t["dp"]):
            st.append((c, d))
        st.append((BLANK, 0))
    return st


def text(state):
    c, d = state
    return c + ("." if d and c != BLANK else "")


def attach(bench):
    for i, n in enumerate(NETS):
        bench.add_net(n, lambda b, i=i: b.pin(i))
    for i, n in enumerate(NETS):
        bench.add_net("drv_" + n, lambda b, i=i: int(b.driven(i)))
    return None


def check(state, bench, txns, replies, tmp):
    rec, start = bench.rec, bench.setup_done
    if any(rec.level_at(n, start - 1) for n in NETS):
        raise Fail("display not blank when setup() returned: some segment or dp was lit")
    for n in NETS:
        if rec.level_at("drv_" + n, start) != 1 or any(v == 0 for c, v in rec.changes["drv_" + n] if c >= start):
            raise Fail(f"pin {n} not driven from setup() on")
    tl = timeline(txns)
    changes = sorted({c for n in NETS for c, _ in rec.changes[n] if c >= start})
    if len(changes) != len(tl) - 1:
        raise Fail(f"expected {len(tl) - 1} display changes, each on one clock, saw {len(changes)} clocks with a change")
    if any(rec.level_at(n, rec.end) for n in NETS):
        raise Fail("display not blank at the end of the run")
    vcd = tmp / "s.vcd"
    write_vcd(vcd, rec, NETS, f_clk=F_CLK, real=True, start=start - 1)
    chan = ":".join(f"{n}={n}" for n in NETS)
    got = [t for _, t in sigrok(vcd, f"seven_segment:{chan}", "seven_segment=decoded-digit", downsample=1)]
    want = [text(s) for s in tl[:-1]]
    if got != want:
        raise Fail(f"display showed {got!r}, expected {want!r}")


# ---------------------------------------------------------------- selftest

class FakeBench:
    """Stand-in for harness.Bench: pin()/driven()/add_net()/rec, driven clock by clock."""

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
        return self.levels[p] if p < 8 else 0

    def driven(self, p):
        return p < 8 and not (p == self.off_pin and self.off_from is not None and self.cycle >= self.off_from)

    def add_net(self, name, fn):
        self.nets[name] = fn
        self.rec.names.append(name)
        self.rec.changes[name] = []
        self.rec._last[name] = None

    def clk(self, levels, n=1):
        for _ in range(n):
            self.levels = list(levels)
            self.rec.log(self.cycle, **{k: f(self) for k, f in self.nets.items()})
            self.cycle += 1


def pins_of(state):
    c, d = state
    segs = SEGS.get(c, "")
    return [1 if s in segs else 0 for s in SEGNAMES] + [d if c != BLANK else 0]


def drive(txns, *, flip=None, drop=None, skew=None, dpflip=None, holds=None, undriven=None):
    """Build the chip's pin waveform from the spec encoding, optionally corrupted.

    flip=(k, segment): state k gets one segment inverted. dpflip=k: state k dp inverted.
    drop=i: transaction i is not shown. skew=(k, j): at state k pin j changes one clock late.
    holds: clocks per state (any values >= 1; default HOLD). undriven=(pin, state k): chip stops driving pin from state k.
    """
    states = timeline(txns)
    if drop is not None:
        kept, pos = [states[0]], 1
        for i, t in enumerate(txns):
            n = len(t["digits"]) + 1
            if i != drop:
                kept += states[pos:pos + n]
            pos += n
        states = kept
    vecs = [pins_of(s) for s in states]
    if flip is not None:
        k, seg = flip
        vecs[k][SEGNAMES.index(seg)] ^= 1
    if dpflip is not None:
        vecs[dpflip][7] ^= 1
    if holds is None:
        holds = [HOLD] * len(vecs)
    fb = FakeBench()
    attach(fb)
    fb.clk([0] * 8, 100)
    fb.setup_done = fb.cycle
    prev = vecs[0]
    fb.clk(prev, holds[0])
    for k, v in enumerate(vecs[1:], 1):
        if undriven is not None and undriven[1] == k:
            fb.off_pin, fb.off_from = undriven[0], fb.cycle
        if skew is not None and skew[0] == k:
            j = skew[1]
            mid = list(v)
            mid[j] = prev[j]
            fb.clk(mid, 1)
            fb.clk(v, holds[k])
        else:
            fb.clk(v, holds[k])
        prev = v
    fb.clk(prev, TAIL)
    return fb


def run_case(txns, **kw):
    fb = drive(txns, **kw)
    with tempfile.TemporaryDirectory() as d:
        try:
            check(None, fb, txns, None, Path(d))
            return "accepted", None
        except Fail as e:
            return "rejected", str(e)


def selftest():
    rng = random.Random(7)
    txns = transactions(rng)
    assert len(txns) >= 3 and len({repr(t) for t in txns}) == len(txns)
    n_states = len(timeline(txns))
    holds = [rng.randint(60, 900) for _ in range(n_states)]   # legal: any hold, any transact timing
    vecs = [pins_of(s) for s in timeline(txns)]
    # a late pin is only a fault if that pin changes at that state; pick one that does
    if vecs[3][2] != vecs[2][2]:
        sk, sj = 3, 2
    else:
        sk, sj = next((k, j) for k in range(1, len(vecs)) for j in range(8) if vecs[k][j] != vecs[k - 1][j])
    cases = [
        ("spec waveform", {}, "accepted"),
        ("spec waveform, varied hold per state", dict(holds=holds), "accepted"),
        ("flipped segment (state 2 segment c)", dict(flip=(2, "c")), "rejected"),
        ("missing transaction (txn 1 not shown)", dict(drop=1), "rejected"),
        (f"one pin one clock late (state {sk}, pin {sj})", dict(skew=(sk, sj)), "rejected"),
        ("wrong dp (state 1)", dict(dpflip=1), "rejected"),
        ("pin d undriven from state 5", dict(undriven=(3, 5)), "rejected"),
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
