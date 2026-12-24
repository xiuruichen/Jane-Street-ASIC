"""Blind round, protocol aud: Renesas SH7058 (SH-2E) AUD branch trace mode, traced-device side.

Spec: SH7058 F-ZTAT Hardware Manual, Rev. 3.0 (09/04). Section 20.3 Branch Trace Mode (printed pp.732-734, PDF
pp.775-777, Figures 20.2 and 20.3); Table 27.17 branch trace rows (printed p.996, PDF p.1039) with Figure 27.26
(PDF p.1040); Table 27.7 clock timing (printed p.976, PDF p.1019) for tcyc.
Pins (the chip is the traced device): P0 AUDCK, P1 AUDSYNC (active low), P2-P5 AUDATA0..3, all outputs.
"""
import bisect
import random
import re
from pathlib import Path

from harness import Fail
from lyrebird.trace import Recorder, sigrok, write_vcd

F_CLK = 60_000_000
MAX_CLKS = 1_000_000                       # choice of this round: cap counted from clock 0
TAIL = 2_000                               # choice of this round: clocks after the last transact returns
CK, SYNC, AD0 = 0, 1, 2
AD = [AD0, AD0 + 1, AD0 + 2, AD0 + 3]     # AD[i] carries AUDATA i
PER_MIN, PER_MAX = 3, 6                    # Table 27.17 tBTCYC = 1 tcyc; Table 27.7 tcyc 50 to 100 ns
DUTY_NUM_LO, DUTY_NUM_HI = 4, 6            # Table 27.17 tBTCKW 40 % to 60 %: 4*period <= 10*high <= 6*period
OFF_MIN, OFF_MAX = 0, 2                    # Table 27.17 hold min 0 ns, delay max 40 ns (2 clocks = 33.3 ns)
IDLE = 0b0011                              # branch trace idle nibble
HDR = {4: 0b1000, 8: 0b1001, 16: 0b1010, 32: 0b1011}   # 10 then AUDATA1-0 size code


def needed_len(prev, addr):
    """Size the chip must send: the smallest of 4, 8, 16, 32 whose upper address bits match the previous address."""
    if (prev >> 4) == (addr >> 4):
        return 4
    if (prev >> 8) == (addr >> 8):
        return 8
    if (prev >> 16) == (addr >> 16):
        return 16
    return 32


def addr_nibs(addr, length):
    """Nibbles in output order: A3-A0 first, then A7-A4 and so on, for the low length bits."""
    return [(addr >> (4 * i)) & 0xF for i in range(length // 4)]


def make_dest(prev, length, rng):
    """A destination whose needed_len against prev is exactly ``length``. Addresses are even (A0 = 0)."""
    if length == 4:
        return (prev & 0xFFFFFFF0) | rng.randrange(0, 16, 2)
    if length == 8:
        nib = rng.choice([x for x in range(16) if x != (prev >> 4) & 0xF])
        return (prev & 0xFFFFFF00) | (nib << 4) | rng.randrange(0, 16, 2)
    if length == 16:
        mid = rng.choice([x for x in range(256) if x != (prev >> 8) & 0xFF])
        return (prev & 0xFFFF0000) | (mid << 8) | rng.randrange(0, 256, 2)
    hi = rng.choice([x for x in range(1 << 16) if x != prev >> 16])
    return (hi << 16) | rng.randrange(0, 1 << 16, 2)


def transactions(rng):
    """Eight branch destinations. Lengths 4, 8, 16 and 32 each appear at least once, in a random order."""
    lens = [4, 8, 16, 32] + [rng.choice([4, 8, 16, 32]) for _ in range(4)]
    rng.shuffle(lens)
    out, prev = [], 0
    for length in lens:
        dest = make_dest(prev, length, rng)
        while dest == prev or any(dest == o["dest"] for o in out):
            dest = make_dest(prev, length, rng)
        out.append({"dest": dest})
        prev = dest
    return out


def expected_windows(txns):
    """(header nibble, address nibbles, length) per branch, from the rule in section 20.3.2."""
    out, prev = [], 0
    for t in txns:
        length = needed_len(prev, t["dest"])
        out.append((HDR[length], addr_nibs(t["dest"], length), length))
        prev = t["dest"]
    return out


def attach(bench):
    """Records the traced device's outputs. The chip drives AUDCK, AUDSYNC and AUDATA3-0."""
    bench.add_net("ck", lambda b: b.pin(CK))
    bench.add_net("sync", lambda b: b.pin(SYNC))
    for i in range(4):
        bench.add_net(f"ad{i}", lambda b, i=i: b.pin(AD[i]))
    bench.add_net("drv_ck", lambda b: int(b.driven(CK)))
    bench.add_net("drv_sync", lambda b: int(b.driven(SYNC)))
    for i in range(4):
        bench.add_net(f"drv_ad{i}", lambda b, i=i: int(b.driven(AD[i])))
    return None


def level_at(times, levels, c):
    i = bisect.bisect_right(times, c) - 1
    return levels[i] if i >= 0 else 0


def check(state, bench, txns, replies, tmp):
    rec = bench.rec
    ch = rec.changes
    lens = {needed_len(prev, t["dest"]) for prev, t in zip([0] + [x["dest"] for x in txns], txns)}
    if lens != {4, 8, 16, 32}:
        raise RuntimeError(f"judge bug: transactions cover lengths {sorted(lens)}")
    rises = [t for t, lv in ch["ck"] if lv == 1]
    falls = [t for t, lv in ch["ck"] if lv == 0]
    if not rises:
        raise Fail("AUDCK never rose")
    start = rises[0]
    # the chip drives AUDCK, AUDSYNC and AUDATA3-0 from the first AUDCK edge to the end
    for p in (CK, SYNC, *AD):
        name = {CK: "drv_ck", SYNC: "drv_sync"}.get(p, f"drv_ad{p - AD0}")
        if rec.level_at(name, start) != 1 or any(lv == 0 for t, lv in ch[name] if t >= start):
            raise Fail(f"{name[4:].upper()} not driven by the chip from AUDCK start to end")
    # AUDCK: period 3 to 6 clocks (50 to 100 ns) and running to the end, high time 40 % to 60 % of each period
    for a, b in zip(rises, rises[1:]):
        if not PER_MIN <= b - a <= PER_MAX:
            raise Fail(f"AUDCK period {b - a} clocks at {b}, allowed {PER_MIN} to {PER_MAX} (50 to 100 ns)")
    if rec.end - rises[-1] > PER_MAX:
        raise Fail(f"AUDCK stopped at clock {rises[-1]}, it must run to the end")
    for r, n in zip(rises, rises[1:]):
        hi, per = falls[bisect.bisect_right(falls, r)] - r, n - r
        if not (DUTY_NUM_LO * per <= 10 * hi <= DUTY_NUM_HI * per):
            raise Fail(f"AUDCK high {hi} clocks of a {per} clock period at {r}, duty must be 40 to 60 %")
    # data and SYNC change 0 to 2 clocks after an AUDCK rising edge
    for name in ["sync"] + [f"ad{i}" for i in range(4)]:
        for t, lv in ch[name]:
            if t <= start:
                continue
            k = bisect.bisect_right(rises, t) - 1
            d = t - rises[k]
            if not (OFF_MIN <= d <= OFF_MAX):
                raise Fail(f"{name} changed {d} clocks ({d * 1e9 / F_CLK:.1f} ns) after the AUDCK rising edge at {rises[k]}, "
                           f"allowed 0 to 2 clocks (max 40 ns)")
    # raw stream: one (SYNC, nibble) sample per AUDCK rising edge. A change on the edge itself is legal (hold 0 ns), so
    # the value belonging to an edge is the level in the clock before it.
    lv = {name: ([t for t, _ in ch[name]], [v for _, v in ch[name]]) for name in ["sync"] + [f"ad{i}" for i in range(4)]}
    samples = [(r, level_at(*lv["sync"], r - 1), sum(level_at(*lv[f"ad{i}"], r - 1) << i for i in range(4)))
               for r in rises]
    wins = expected_windows(txns)
    i, n, win = 0, len(samples), 0
    while i < n:
        r, sync, nib = samples[i]
        if sync == 0:
            raise Fail(f"AUDSYNC low at clock {r} outside a branch address")
        if nib == IDLE:
            i += 1
            continue
        if nib not in HDR.values():
            raise Fail(f"nibble {nib:04b} at clock {r} while AUDSYNC is high, expected 0011 or a header 10xx")
        if win >= len(wins):
            raise Fail(f"branch header at clock {r} after the last transaction ({len(txns)} expected)")
        hdr, want, length = wins[win]
        if nib != hdr:
            raise Fail(f"branch {win}: header {nib:04b} at clock {r}, expected {hdr:04b} ({length} bit address)")
        i += 1
        for j, wn in enumerate(want):
            if i >= n:
                raise Fail(f"run ended inside branch {win}")
            r2, s2, n2 = samples[i]
            if s2 != 0:
                raise Fail(f"branch {win}: AUDSYNC high after {j} of {len(want)} address nibbles")
            if n2 != wn:
                raise Fail(f"branch {win}: address nibble {j} is {n2:X}, expected {wn:X} ({length} bit address)")
            i += 1
        if i >= n:
            raise Fail(f"branch {win}: AUDSYNC not negated before the run ended")
        r2, s2, n2 = samples[i]
        if s2 != 1 or n2 != IDLE:
            raise Fail(f"branch {win}: after the address the chip must negate AUDSYNC and send 0011, got sync {s2} nibble {n2:04b}")
        win += 1
    if win != len(txns):
        raise Fail(f"{win} branch addresses, expected {len(txns)}")
    if len(replies) != len(txns):
        raise Fail(f"transact returned {len(replies)} results for {len(txns)} transactions")
    # decoder readback: the aud decoder's destination annotations, in order
    names = ["ck", "sync"] + [f"ad{i}" for i in range(4)]
    vcd = Path(tmp) / "aud.vcd"
    # The decoder samples at the instant of the edge, so its view has AUDCK one clock early (same samples as above).
    view = Recorder(names)
    view.changes = {n: ch[n] for n in names}
    view.changes["ck"] = [(max(t - 1, 0), v) for t, v in ch["ck"]]
    view.end = rec.end
    write_vcd(vcd, view, names=names, real=True, start=max(start - 3, 0))
    decoder = "aud:audck=ck:naudsync=sync:audata3=ad3:audata2=ad2:audata1=ad1:audata0=ad0"
    got = [t for _, t in sigrok(vcd, decoder, "aud=dest") if re.fullmatch(r"0x[0-9A-F]{8}", t)]
    want_txt = ["0x%08X" % t["dest"] for t in txns]
    if got != want_txt:
        raise Fail(f"sigrok aud decoder read {got}, expected {want_txt}")


# ---------------------------------------------------------------- selftest

class FakeBench:
    def __init__(self, lists):
        self.rec = Recorder([])
        self.nets = {}
        self.devices = []
        self.setup_done = 0
        self.cycle = 0
        self.lists = lists

    def lv(self, name):
        t, lv = self.lists[name]
        return level_at(t, lv, self.cycle)

    def add_net(self, name, fn):
        self.nets[name] = fn
        self.rec.names.append(name)
        self.rec.changes[name] = []
        self.rec._last[name] = None


def build(txns, *, period=4, hi=2, off_data=1, off_sync=1, gap=1, flip=None, hdr_bad=None, rev=None,
          gap_bad=False, drop=None, stop=False, wobble=0, undriven_ck=False, undriven_ad=False, start=200):
    """Scripted chip. Sample k (AUDCK rising edge R_k = start + period * k) carries the value set at R_(k-1) + offset."""
    samples = [(1, IDLE)]
    prev = 0
    for idx, t in enumerate(txns):
        if idx == drop:
            continue
        length = needed_len(prev, t["dest"])
        nibs = addr_nibs(t["dest"], length)
        if flip == idx:
            nibs[1] ^= 1
        if rev == idx:
            nibs = nibs[::-1]
        h = HDR[length]
        if hdr_bad == idx:
            h = HDR[32 if length != 32 else 4]
        samples.append((1, h))
        samples += [(0, x) for x in nibs]
        for g in range(gap):
            idle = 0b0010 if (gap_bad and idx == 0 and g == 0) else IDLE
            samples.append((1, idle))
        prev = t["dest"]
    samples += [(1, IDLE)] * 3
    R = [start + period * k + (wobble if k > 9 else 0) for k in range(len(samples) + 2)]
    ev = {"ck": ([0], [0]), "sync": ([0], [1]), "ad0": ([0], [0]), "ad1": ([0], [0]), "ad2": ([0], [0]), "ad3": ([0], [0])}
    for k in range(len(samples) + 2):
        ev["ck"][0].append(R[k])
        ev["ck"][1].append(1)
        ev["ck"][0].append(R[k] + hi)
        ev["ck"][1].append(0)
    for k, (s, x) in enumerate(samples):
        if k == 0:
            ev["sync"] = ([0], [s])
            for i in range(4):
                ev[f"ad{i}"] = ([0], [(x >> i) & 1])
            continue
        ps, px = samples[k - 1]
        if s != ps:
            ev["sync"][0].append(R[k - 1] + off_sync)
            ev["sync"][1].append(s)
        if x != px:
            for i in range(4):
                if ((x >> i) & 1) != ((px >> i) & 1):
                    ev[f"ad{i}"][0].append(R[k - 1] + off_data)
                    ev[f"ad{i}"][1].append((x >> i) & 1)
    lists = {}
    for name, (times, levels) in ev.items():
        pairs = sorted(zip(times, levels), key=lambda p: p[0])
        t2, l2 = [], []
        for t, v in pairs:
            if l2 and l2[-1] == v:
                continue
            if t2 and t2[-1] == t:
                l2[-1] = v
                continue
            t2.append(t)
            l2.append(v)
        lists[name] = (t2, l2)
    lists["drv_ck"] = ([0], [0 if undriven_ck else 1])
    lists["drv_sync"] = ([0], [1])
    for i in range(4):
        lists[f"drv_ad{i}"] = ([0], [0 if undriven_ad else 1])
    horizon = R[len(samples) + 1] + (5 * period if stop else hi + 1)
    return lists, horizon


def run_fake(txns, **kw):
    lists, horizon = build(txns, **kw)
    fb = FakeBench(lists)
    pins = {"ck": lambda b: b.lv("ck"), "sync": lambda b: b.lv("sync")}
    for i in range(4):
        pins[f"ad{i}"] = lambda b, i=i: b.lv(f"ad{i}")
    for name in ("drv_ck", "drv_sync", "drv_ad0", "drv_ad1", "drv_ad2", "drv_ad3"):
        pins[name] = lambda b, name=name: b.lv(name)
    for name, fn in pins.items():
        fb.add_net(name, fn)
    for c in range(horizon):
        fb.cycle = c
        fb.rec.log(c, **{n: f(fb) for n, f in fb.nets.items()})
    return fb, [None] * len(txns)


def selftest():
    import tempfile
    rng = random.Random(11)
    txns = transactions(rng)
    assert len(txns) >= 3 and len({repr(t) for t in txns}) == len(txns)
    wins = expected_windows(txns)
    long_idx = next(i for i, (_, want, _) in enumerate(wins) if len(want) >= 2)
    flip_idx = next(i for i, (_, want, _) in enumerate(wins) if len(want) >= 2 and i != long_idx) \
        if sum(len(w[1]) >= 2 for w in wins) >= 2 else long_idx
    assert len(wins[flip_idx][1]) >= 2 and len(wins[long_idx][1]) >= 2
    cases = [
        ("spec waveform (15 MHz: period 4 clocks, high 2, data and SYNC 1 clock after the edge)", dict(), "accepted"),
        ("legal: 10 MHz, period 6 clocks, high 3", dict(period=6, hi=3), "accepted"),
        ("legal: 12 MHz, period 5 clocks, high 2 (40 %)", dict(period=5, hi=2), "accepted"),
        ("legal: 12 MHz, period 5 clocks, high 3 (60 %)", dict(period=5, hi=3), "accepted"),
        ("legal: data and SYNC on the edge (0 ns)", dict(off_data=0, off_sync=0), "accepted"),
        ("legal: data 0 and SYNC 2 clocks after the edge", dict(off_data=0, off_sync=2), "accepted"),
        ("legal: data and SYNC 2 clocks (33.3 ns) after the edge", dict(off_data=2, off_sync=2), "accepted"),
        ("legal: three 0011 idles between branches", dict(gap=3), "accepted"),
        ("AUDCK period 7 clocks (8.6 MHz)", dict(period=7, hi=3), "rejected"),
        ("AUDCK period 2 clocks (30 MHz)", dict(period=2, hi=1), "rejected"),
        ("AUDCK period 3 clocks, high 1 (33 %)", dict(period=3, hi=1), "rejected"),
        ("AUDCK period 6 clocks, high 4 (67 %)", dict(period=6, hi=4), "rejected"),
        ("one AUDCK period stretched to 7 clocks", dict(wobble=3), "rejected"),
        ("AUDCK stops before the end", dict(stop=True), "rejected"),
        ("data changed 3 clocks (50 ns) after the AUDCK rising edge", dict(off_data=3), "rejected"),
        ("AUDSYNC changed 3 clocks (50 ns) after the AUDCK rising edge", dict(off_sync=3), "rejected"),
        ("address nibble 1 of a long-address branch flipped (payload)", dict(flip=flip_idx), "rejected"),
        ("branch header of a longer address sent (size code wrong)", dict(hdr_bad=1), "rejected"),
        ("address nibbles most significant first", dict(rev=long_idx), "rejected"),
        ("no 0011 between the address and the next header (gap 0)", dict(gap=0), "rejected"),
        ("idle nibble 0010 instead of 0011 (first gap)", dict(gap_bad=True), "rejected"),
        ("branch 2 not sent (one branch missing)", dict(drop=2), "rejected"),
        ("AUDCK not driven by the chip", dict(undriven_ck=True), "rejected"),
        ("AUDATA not driven by the chip", dict(undriven_ad=True), "rejected"),
    ]
    ok = True
    for name, kw, want in cases:
        fb, replies = run_fake(txns, **kw)
        with tempfile.TemporaryDirectory() as d:
            try:
                check(None, fb, txns, replies, Path(d))
                verdict, why = "accepted", None
            except Fail as e:
                verdict, why = "rejected", str(e)
        print(f"{name} -> {verdict}" + (f": {why}" if why else ""))
        ok &= verdict == want
    if not ok:
        raise SystemExit("selftest: unexpected verdict")
    print("selftest passed")


def seeds(n=20):
    """Spec waveform for seeds 0..n-1: each seed gives three or more different transactions, all four sizes, and the
    decoder reads them back."""
    import tempfile
    for seed in range(n):
        txns = transactions(random.Random(seed))
        assert len({repr(t) for t in txns}) >= 3
        fb, replies = run_fake(txns)
        with tempfile.TemporaryDirectory() as d:
            check(None, fb, txns, replies, Path(d))
    print(f"{n} seeds passed")


if __name__ == "__main__":
    selftest()
    seeds()
