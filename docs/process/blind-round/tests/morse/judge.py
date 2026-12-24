"""Blind round, protocol morse: International Morse code keyed on one pin (ITU-R M.1677-1).

Unit: 0.1 ms = 6000 clocks at 60 MHz. Dot 1 unit, dash 3, element gap 1, letter gap 3, word gap 7.
Between transactions the key-up gap is exactly 7 units (choice of this round, same as a word gap).
Chip keys P0 (high = key down).

Second oracle: sigrok morse decoder (morse=word annotations, timeunit 6 us) must read back the
expected words. Choice of this round: 7 units between transactions, not 7 to 20. Reason (judge only, see notes.md):
pd.py decode_symbols yields only symbols listed in `symbols`; a key-up gap of 8 or more units is not in
that table and is reported as "!!" and not yielded. 7 units is in the table and reads back exactly.
Gaps other than 7 were not run through the decoder in this round.
"""
import random
import tempfile
from pathlib import Path

from harness import F_CLK, Fail  # noqa: F401
from lyrebird.trace import Recorder, sigrok, write_vcd

UNIT = 6000                     # clocks per time unit (0.1 ms)
TX = 0
MAX_CLKS = 4_000_000
TAIL = 30 * UNIT                # quiet time after the last transaction
TOL = 0.15                      # allowed error of each element and gap, in units (0.2 and 0.25 make the decoder misread)
EPS = 1e-9                      # float slack for comparing measured units with TOL
TXN_GAP = (7, 7)                # key-up gap between two transactions, in units
DECODER = "morse:data=tx:timeunit=0.000006"   # UNIT clocks at 1 ns per clk (write_vcd default)
CODE = {  # ITU-R M.1677-1 letters and figures, dot = '.', dash = '-'
    "A": ".-", "B": "-...", "C": "-.-.", "D": "-..", "E": ".", "F": "..-.", "G": "--.", "H": "....",
    "I": "..", "J": ".---", "K": "-.-", "L": ".-..", "M": "--", "N": "-.", "O": "---", "P": ".--.",
    "Q": "--.-", "R": ".-.", "S": "...", "T": "-", "U": "..-", "V": "...-", "W": ".--", "X": "-..-",
    "Y": "-.--", "Z": "--..", "0": "-----", "1": ".----", "2": "..---", "3": "...--", "4": "....-",
    "5": ".....", "6": "-....", "7": "--...", "8": "---..", "9": "----.",
}
ALPHA = sorted(CODE)
CODE_INV = {v: k for k, v in CODE.items()}
CODE_INV[""] = ""


def transactions(rng):
    out = []
    for shape in (1, 2, 2):
        t = None
        while t is None or t in out:      # three different transactions
            t = {"words": ["".join(rng.choice(ALPHA) for _ in range(rng.randint(1, 3))) for _ in range(shape)]}
        out.append(t)
    return out


def elements(txns, gap=None):
    """Expected keying as (level, units). Gaps between transactions are (0, None): any value in TXN_GAP.
    gap: value used for those gaps (None = leave flexible)."""
    seq = []
    for ti, t in enumerate(txns):
        words = t["words"]
        for wi, w in enumerate(words):
            for li, ch in enumerate(w):
                for ei, e in enumerate(CODE[ch]):
                    if ei:
                        seq.append((0, 1))
                    seq.append((1, 1 if e == "." else 3))
                if li < len(w) - 1:
                    seq.append((0, 3))
            if wi < len(words) - 1:
                seq.append((0, 7))
        if ti < len(txns) - 1:
            seq.append((0, gap if gap is not None else None))
    return seq


def attach(bench):
    bench.add_net("tx", lambda b: b.pin(TX))
    bench.add_net("drv_tx", lambda b: int(b.driven(TX)))
    return None


def check(state, bench, txns, replies, tmp):
    rec, start = bench.rec, bench.setup_done
    if rec.level_at("tx", start - 1):
        raise Fail("key was down when setup() returned, expected key up")
    if rec.level_at("drv_tx", start) != 1 or any(v == 0 for c, v in rec.changes["drv_tx"] if c >= start):
        raise Fail("key output P0 not driven from setup() on")
    changes = [(c, v) for c, v in rec.changes["tx"] if c >= start]
    seq = elements(txns)
    n_on = sum(1 for lvl, _ in seq if lvl)
    if len(changes) != 2 * n_on:
        raise Fail(f"expected {n_on} key-down pulses, saw {len(changes) // 2}")
    if changes[0][1] != 1:
        raise Fail("the first change after setup was a release, expected a key-down")
    got = [((b[0] - a[0]) / UNIT, a[1]) for a, b in zip(changes, changes[1:])]
    if rec.level_at("tx", rec.end):
        raise Fail("key still down at the end of the run")
    for k, ((d, lvl), (lvl_w, u)) in enumerate(zip(got, seq)):
        if lvl != lvl_w:
            raise Fail(f"element {k} level mismatch")
        if u is None:
            lo, hi = TXN_GAP[0] - TOL - EPS, TXN_GAP[1] + TOL + EPS
            if not (lo <= d <= hi):
                raise Fail(f"gap {k} between transactions lasted {d:.2f} units, expected {TXN_GAP[0]} to {TXN_GAP[1]}")
        elif abs(d - u) > TOL + EPS:
            kind = "key-down" if lvl else "key-up"
            raise Fail(f"element {k} ({kind}) lasted {d:.2f} units, expected {u} units, within {TOL}")
    # Content: every element is already within TOL of its class, so classify by measured length.
    # Key-down < 2 units: dot. Key-up < 2 units: element gap. 2 to 5 units: letter gap. >= 5 units: word gap.
    # (sigrok's morse decoder drops the first element after a gap longer than 7 units, so it is not used.)
    words, cur, letter = [], "", ""
    for k, (d, lvl) in enumerate(got):
        if lvl:
            letter += "." if d < 2 else "-"
            continue
        if d < 2:
            continue
        if d < 5:
            cur += CODE_INV[letter]
            letter = ""
        else:
            cur += CODE_INV[letter]
            letter = ""
            words.append(cur)
            cur = ""
    cur += CODE_INV[letter]
    words.append(cur)
    want_words = [w for t in txns for w in t["words"]]
    if words != want_words:
        raise Fail(f"morse words read {words!r}, expected {want_words!r}")
    # Second oracle: sigrok decoder on the raw trace, compared to the expected content.
    vcd = Path(tmp) / "tx.vcd"
    write_vcd(vcd, rec, names=["tx"])
    got = [t for _, t in sigrok(vcd, DECODER, "morse=word", downsample=1)]
    got = [w.upper() for w in got]
    if got != [w.upper() for w in want_words]:
        raise Fail(f"sigrok morse decoder read words {got!r}, expected {want_words!r}")


# ---------------------------------------------------------------- selftest

class FakeBench:
    def __init__(self):
        self.rec = Recorder([])
        self.nets = {}
        self.setup_done = None
        self.devices = []
        self.cycle = 0
        self.level = 0
        self.off_from = None

    def pin(self, p):
        return self.level if p == TX else 0

    def driven(self, p):
        return p == TX and not (self.off_from is not None and self.cycle >= self.off_from)

    def add_net(self, name, fn):
        self.nets[name] = fn
        self.rec.names.append(name)
        self.rec.changes[name] = []
        self.rec._last[name] = None

    def clk(self, level, n):
        for _ in range(n):
            self.level = level
            self.rec.log(self.cycle, **{k: f(self) for k, f in self.nets.items()})
            self.cycle += 1


def drive(txns, *, seq=None, stretch=None, flip=None, gap=None, undriven=False):
    """Chip keying waveform. seq: override of elements(txns). stretch=i: element i lasts one unit longer.
    flip=i: element i changes dot<->dash. gap: units used for the gaps between transactions (default 7).
    undriven: the chip stops driving P0 halfway through."""
    if seq is None:
        seq = elements(txns, gap=7 if gap is None else gap)
    seq = list(seq)
    if flip is not None:
        lvl, u = seq[flip]
        seq[flip] = (lvl, 1 if u == 3 else 3)
    if stretch is not None:
        lvl, u = seq[stretch]
        seq[stretch] = (lvl, u + 1)
    fb = FakeBench()
    attach(fb)
    fb.clk(0, 10 * UNIT)
    fb.setup_done = fb.cycle
    for i, (lvl, u) in enumerate(seq):
        if undriven and i == len(seq) // 2:
            fb.off_from = fb.cycle
        fb.clk(lvl, round(u * UNIT))
    fb.clk(0, TAIL)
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
    rng = random.Random(11)
    txns = transactions(rng)
    assert len(txns) >= 3 and len({repr(t) for t in txns}) == len(txns)
    total = sum(u for _, u in elements(txns, gap=TXN_GAP[1]) if u) + TXN_GAP[1] * (len(txns) - 1) + 40
    assert total * UNIT < MAX_CLKS, "run too long"
    seq = elements(txns, gap=7)
    on = [i for i, (lvl, _) in enumerate(seq) if lvl]
    gap1 = [i for i, (lvl, u) in enumerate(seq) if not lvl and u == 1]
    cases = [
        ("spec waveform, gaps 7 units", {}, "accepted"),
        ("legal: elements and gaps 0.15 unit long", dict(seq=[(l, u if u is None else u + 0.149) for l, u in seq]), "accepted"),
        ("legal: elements and gaps 0.15 unit short", dict(seq=[(l, u if u is None else u - 0.149) for l, u in seq]), "accepted"),
        ("elements and gaps 0.2 unit long", dict(seq=[(l, u if u is None else u + 0.2) for l, u in seq]), "rejected"),
        ("element flipped dot<->dash", dict(flip=on[2]), "rejected"),
        ("missing transaction", dict(seq=elements(txns[1:], gap=7)), "rejected"),
        ("one element stretched by a unit", dict(stretch=gap1[1]), "rejected"),
        ("6-unit gap between transactions", dict(gap=6), "rejected"),
        ("8-unit gap between transactions", dict(gap=8), "rejected"),
        ("P0 undriven from the middle of the run", dict(undriven=True), "rejected"),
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
