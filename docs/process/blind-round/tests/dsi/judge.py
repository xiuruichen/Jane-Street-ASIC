"""Blind round, protocol dsi: Tridonic DSI forward channel, one-way frames from controller to ballast.

Spec: Tridonic "DSI Spezifikation", V2.0, 20.07.2001, section on the forward channel (Manchester coding, frame structure:
1 start bit, 1 Manchester data byte, 4 stop bits, 21 bit times of 833 us, settling time 5 ms, 1200 baud).
Pin: P0 DSI line at logic level (idle low, logic 1 high). The 10-15 V level shifter is outside this test.
Clock 60 MHz: 1 clock = 16.67 ns; one half-bit (833.3 us) is 50000 clocks.
"""
import random

from harness import F_CLK, Fail
from lyrebird.trace import Recorder, sigrok, write_vcd  # noqa: E402

MAX_CLKS = 6_000_000             # choice of this round: run cap (see sheet "Run")
LEAD = 10 * F_CLK // 1000             # sigrok view only: 10 ms idle lead-in before the first frame (600000 clocks)
DECODER = "dsi:dsi=line:polarity=active-high"
TAIL = 1_100_000                 # choice of this round: clocks after the last transact returns; covers one full frame (21 x 50000 = 1050000)
P = 0                                 # DSI line
HB = F_CLK // 1200                    # one transmission bit, 833.3 us, in clocks (50000)
FRAME = 21                            # 1 start + 16 Manchester half-bits + 4 stop
SETTLE = 5 * F_CLK // 1000            # 5 ms between frames, clocks (300000)
SETTLE_SLACK = 4                      # clocks; choice of this round: frame end is a fractional bit time, so allow 4 clocks rounding
TOL = 0.10                           # bit time tolerance (+-10 percent)
SEP = 5.5 * HB                        # a low run this long or longer separates two frames


def transactions(rng):
    vals = rng.sample(range(256), 3)
    return [{"data": v} for v in vals]


def attach(bench):
    bench.add_net("line", lambda b: b.pin(P))
    bench.add_net("drv_line", lambda b: int(b.driven(P)))


def frames(rec, start):
    """Group the line's edges after start into frames. A frame starts at a rising edge that follows a low run of SEP or more."""
    out, cur, prev_c = [], None, start - 1
    for c, v in rec.changes["line"]:
        if c < start:
            continue
        if cur is None and v == 0:
            raise Fail("line went low before any frame")
        if v == 1 and (cur is None or c - prev_c >= SEP):
            cur = []
            out.append(cur)
        cur.append((c, v))
        prev_c = c
    return out


def decode(fr):
    """Return the data byte of one frame, or raise Fail with the reason."""
    if fr[0][1] != 1:
        raise Fail("frame does not start with a rising edge")
    ps = []                               # (slot index, level) per edge
    p = 0
    for i, (c, v) in enumerate(fr):
        if i:
            dur = c - fr[i - 1][0]
            k = round(dur / HB)
            if k < 1 or abs(dur - k * HB) > TOL * k * HB:
                raise Fail(f"half-bit timing off: {dur} clocks between two edges, expected a multiple of {HB} within 10 percent")
            p += k
        if p >= FRAME:
            raise Fail("transition after the stop bits, frame longer than 21 bit times")
        ps.append((p, v))
    slots, j = [], 0
    for s in range(FRAME):
        while j + 1 < len(ps) and ps[j + 1][0] <= s:
            j += 1
        slots.append(ps[j][1] if ps[j][0] <= s else 0)
    if slots[0] != 1:
        raise Fail("start bit is not logic 1")
    val = 0
    for b in range(8):
        a, c2 = slots[1 + 2 * b], slots[2 + 2 * b]
        if a == c2:
            raise Fail(f"Manchester violation: data bit {7 - b} has no mid-bit transition")
        val = (val << 1) | a              # high then low is logic 1
    if slots[17:21] != [0, 0, 0, 0]:
        raise Fail("stop bits are not logic 0")
    return val


def check(state, bench, txns, replies, tmp):
    rec, start = bench.rec, bench.setup_done
    if rec.level_at("line", start - 1) != 0:
        raise Fail("line must be low (idle) when setup() returns")
    for c, v in rec.changes["drv_line"]:
        if c >= start - 1 and v == 0:
            raise Fail("line not driven from setup() on")
    if rec.level_at("drv_line", start - 1) != 1:
        raise Fail("line not driven from setup() on")
    fr = frames(rec, start)
    if len(fr) != len(txns):
        raise Fail(f"expected {len(txns)} frames, saw {len(fr)}")
    got = [decode(f) for f in fr]
    want = [t["data"] for t in txns]
    for i, (g, w) in enumerate(zip(got, want)):
        if g != w:
            raise Fail(f"frame {i + 1} data byte 0x{g:02X}, expected 0x{w:02X}")
    for i in range(len(fr) - 1):
        # frame end = 21 bit times after the frame's first edge, using the frame's own measured bit time (the frame may
        # be up to 10 percent fast or slow; a nominal end would shorten or lengthen the settling time by that amount)
        p_last, p = 0, [0]
        for (c0, _), (c1, _) in zip(fr[i], fr[i][1:]):
            p_last += round((c1 - c0) / HB)
            p.append(p_last)
        tb = (fr[i][-1][0] - fr[i][0][0]) / p[-1]
        frame_end = fr[i][0][0] + FRAME * tb
        gap = fr[i + 1][0][0] - frame_end
        if gap < SETTLE - SETTLE_SLACK:
            raise Fail(f"settling time after frame {i + 1} is {gap} clocks, expected at least {SETTLE} (5 ms)")
    if rec.level_at("line", rec.end):
        raise Fail("line not low at the end of the run")
    # Second check: the sigrok dsi decoder must read the same data bytes, in the same order.
    # Derived view: the raw trace with a 10 ms idle lead-in prepended. Without it the decoder drops the first frame
    # (measured: 3 frames sent, 2 decoded). The lead-in is idle low, so the chip's own timing is unchanged.
    view = Recorder(["line"])
    view.changes["line"] = [(0, 0)] + [(c + LEAD, v) for c, v in rec.changes["line"]]
    view.end = rec.end + LEAD
    vcd = tmp / "dsi.vcd"
    write_vcd(vcd, view, names=["line"], real=True)
    got_dec = [t for _, t in sigrok(vcd, DECODER, "dsi=raw", downsample=50) if t.startswith("Data:")]
    got_dec = [int(t.split(":", 1)[1].strip(), 16) for t in got_dec]
    if got_dec != want:
        shown = [f"0x{g:02X}" for g in got_dec]
        raise Fail(f"sigrok dsi decoder read data bytes {shown}, expected {[f'0x{w:02X}' for w in want]}")


# ---------------------------------------------------------------- selftest

class FakeBench:
    def __init__(self):
        self.rec = Recorder([])
        self.nets = {}
        self.setup_done = None
        self.line = 0
        self.drv = 1
        self.t = 0

    def pin(self, p):
        return self.line

    def driven(self, p):
        return self.drv

    def add_net(self, name, fn):
        self.nets[name] = fn
        self.rec.names.append(name)
        self.rec.changes[name] = []
        self.rec._last[name] = None

    def set(self, t, line=None, drv=None):
        self.line = self.line if line is None else line
        self.drv = self.drv if drv is None else drv
        self.rec.log(t, line=self.line, drv_line=self.drv)


def slot_levels(byte, flip_bit=None, bad_pair=None):
    lv = [1]
    for b in range(8):
        bit = (byte >> (7 - b)) & 1
        if flip_bit == b:
            bit ^= 1
        pair = [1, 0] if bit else [0, 1]
        if bad_pair == b:
            pair = [pair[0], pair[0]]
        lv += pair
    return lv + [0, 0, 0, 0]


def wave(txns, *, gaps=None, flip=None, drop=None, early=None, bad_pair=None, undriven=False):
    """Spec waveform. flip=(frame, bit): one payload bit inverted. drop=i: transaction i not sent.
    early=frame: the first edge of that frame from slot 3 on comes 16000 clocks early.
    bad_pair=(frame, bit): that data bit has no mid-bit transition. undriven: line stops being driven after frame 1."""
    fb = FakeBench()
    attach(fb)
    sent = [t for i, t in enumerate(txns) if i != drop]
    gaps = gaps or [SETTLE] * len(sent)
    fb.set(0, line=0, drv=1)
    fb.setup_done = 8
    t0 = 8
    early_done = False
    for fi, x in enumerate(sent):
        fbit = flip[1] if flip and flip[0] == fi else None
        bpair = bad_pair[1] if bad_pair and bad_pair[0] == fi else None
        lv = slot_levels(x["data"], fbit, bpair)
        if undriven and fi == 1:
            fb.set(t0 - 1, drv=0)
        for s, v in enumerate(lv):
            tt = t0 + s * HB
            if early == fi and not early_done and s >= 3 and lv[s] != lv[s - 1]:
                tt -= 16_000
                early_done = True
            fb.set(tt, line=v)
        t0 = t0 + FRAME * HB + gaps[fi]
    fb.set(t0 + TAIL, line=0)
    return fb


def run_case(txns, **kw):
    import tempfile
    from pathlib import Path
    fb = wave(txns, **kw)
    try:
        check(None, fb, txns, None, Path(tempfile.mkdtemp()))
        return "accepted", None
    except Fail as e:
        return "rejected", str(e)


def selftest():
    rng = random.Random(5)
    txns = transactions(rng)
    assert len(txns) >= 3 and len({t["data"] for t in txns}) == len(txns)
    cases = [
        ("spec waveform, 5 ms settling", {}, "accepted"),
        ("legal: settling 6.5 ms and 7.5 ms", dict(gaps=[390_000, 450_000, SETTLE]), "accepted"),
        ("payload bit flipped (frame 2, bit 3)", dict(flip=(1, 3)), "rejected"),
        ("missing transaction (frame 2 not sent)", dict(drop=1), "rejected"),
        ("timing: one edge 0.32 bit early (frame 2)", dict(early=1), "rejected"),
        ("settling time 4 ms (frame 1 to 2)", dict(gaps=[240_000, SETTLE, SETTLE]), "rejected"),
        ("Manchester violation (frame 2, bit 5)", dict(bad_pair=(1, 5)), "rejected"),
        ("line undriven after frame 1", dict(undriven=True), "rejected"),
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
