"""Blind round, protocol em4305: EM4305 125 kHz read/write tag, reader side through an EM4095 AFE.

Spec: EM Microelectronic AN604010 v1.0 (EM4095 AFE communication with EM4205/EM4305), sections on reader-to-tag
downlink (stop field, bits, command, address, data with parity) and tag-to-reader response (Manchester, OK pattern,
45 data bits). EM4305 datasheet Table 12 (data structure) not reachable here: layout follows AN604010, cross-checked
against the public reader decoder (see notes.md).
Pins: P0 MOD (output, to EM4095 mod pin; high = field damped), P1 DEMOD_OUT (input, from EM4095).
Clock 60 MHz; RF = 125 kHz, so one RF cycle = 480 clocks exactly.
"""
import bisect
import random
import tempfile
from pathlib import Path

from harness import F_CLK, Fail
from lyrebird.trace import Recorder, sigrok

MAX_CLKS = 6_000_000                  # choice of this round: run cap (see sheet "Run")
TAIL = 1_200_000                      # choice of this round: clocks after the last transact returns; covers the last frame and, for a read, its answer
MOD, DEMOD = 0, 1
RF = 480                              # clocks per RF cycle (60 MHz / 125 kHz)
CELL = 32 * RF                        # one downlink bit: 32 RF cycles
STOP_MIN = 48 * RF                    # first field stop, sheet range 48 to 100 RF (AN: 32 to 100)
STOP_MAX = 100 * RF
FRAME_MIN = 40 * RF                   # choice of this round: a high pulse this long or longer starts a frame
LOW17 = 17 * RF                       # MOD low after the stop field
HALF = 16 * RF                        # uplink Manchester half bit (RF/32)
RESP_BIT = 2 * HALF                   # uplink bit, 32 RF
RESP_DELAY = 60_000                   # choice of this round: tag answers 1 ms after the last command bit
TAG_BUSY = 360_000                    # choice of this round: 6 ms wait after a write frame (AN: tPC+tWEE, no number)
GAP_AFTER_WRITE = TAG_BUSY + 40 * RF  # spec-legal gap used by the spec waveform
GAP_AFTER_READ = RESP_DELAY + 53 * RESP_BIT + 48_000  # answer ends, then 100 RF more
WRITE_CMD = [0, 1, 0, 1]              # first transmitted; last bit is even parity over the three command bits
READ_CMD = [1, 0, 0, 1]
OK = [0, 0, 0, 0, 1, 0, 1, 0]
EDGE_TOL = 4                          # clocks an edge may sit off its nominal RF-grid position; sheet line 13 (4 clocks, 67 ns).
                                      # The grid is anchored at the measured first-stop fall, so that edge's own error is
                                      # absorbed. Not cumulative. The stop length is two edges, so its check uses 2 * EDGE_TOL.


def addr_bits(a):
    """Address: 4 bits LSB first, 2 zero bits, one even parity bit over those 6 bits (7 bits)."""
    b = [(a >> i) & 1 for i in range(4)] + [0, 0]
    return b + [sum(b) % 2]


def data_bits(word):
    """45 bits: D0..D7, P0 (even parity of D0..D7), D8..D15, P1, D16..D23, P2, D24..D31, P3, PC0..PC7, stop 0."""
    out = []
    by = [(word >> (8 * k)) & 0xFF for k in range(4)]
    for v in by:
        row = [(v >> i) & 1 for i in range(8)]
        out += row + [sum(row) % 2]
    out += [sum((by[k] >> j) & 1 for k in range(4)) % 2 for j in range(8)]
    return out + [0]


def decode_data(d):
    if len(d) != 45:
        raise Fail("data field length")
    by = []
    for k in range(4):
        row = d[9 * k:9 * k + 8]
        if (sum(row) + d[9 * k + 8]) % 2:
            raise Fail(f"row parity error in data byte {k}")
        by.append(sum(b << i for i, b in enumerate(row)))
    col = d[36:44]
    for j in range(8):
        if (sum((by[k] >> j) & 1 for k in range(4)) + col[j]) % 2:
            raise Fail(f"column parity error in bit {j}")
    if d[44]:
        raise Fail("stop bit not 0")
    return sum(v << (8 * k) for k, v in enumerate(by))


def longest_ones_run(bits):
    best = run = 0
    for b in bits:
        run = run + 1 if b else 0
        best = max(best, run)
    return best


def pick_value(rng, index):
    """Random 32-bit word whose write frame has at most 8 consecutive 1 bits. Choice of this round, forced by the
    sigrok readback: pd_em4305.py ends write mode after 300 RF with no gap (nogap). Nine ones are over 300 RF and
    fail the readback (tested for 6 indices); eight ones pass. The sheet states this limit."""
    while True:
        v = rng.randrange(1 << 32)
        if longest_ones_run([0] + WRITE_CMD + addr_bits(index) + data_bits(v)) <= 8:
            return v


def transactions(rng):
    a, b = rng.sample(range(16), 2)
    return [
        {"op": "write", "index": a, "value": pick_value(rng, a)},
        {"op": "read", "index": a},
        {"op": "write", "index": b, "value": pick_value(rng, b)},
    ]


def lvl_at(times, levels, c):
    i = bisect.bisect_right(times, c) - 1
    return levels[i] if i >= 0 else 0


class Tag:
    """EM4305 model: decodes the reader downlink from MOD and answers reads on DEMOD. Memory starts at 0."""

    def __init__(self):
        self.mem = {}
        self.mod = 0
        self.high_at = None
        self.frame = None
        self.busy_until = 0
        self.tx = None
        self.demod = 0
        self.demod_changes = []

    def __call__(self, bench, c):
        m = bench.pin(MOD)
        if m != self.mod:
            if m:
                self.high_at = c
            elif self.high_at is not None and c - self.high_at >= FRAME_MIN and c >= self.busy_until:
                self.frame = {"t0": c + LOW17, "bits": [], "n": None}
            self.mod = m
        f = self.frame
        if f is not None and c == f["t0"] + len(f["bits"]) * CELL + 8 * RF:
            f["bits"].append(0 if bench.pin(MOD) else 1)
            if len(f["bits"]) == 5:
                cmd = f["bits"][1:5]
                if cmd == READ_CMD:
                    f["n"] = 12
                elif cmd == WRITE_CMD:
                    f["n"] = 57
                else:
                    self.frame = None
            if f is not None and f["n"] is not None and len(f["bits"]) == f["n"]:
                bits, end = f["bits"], f["t0"] + f["n"] * CELL
                self.frame = None
                addr = sum(bits[5 + i] << i for i in range(4))
                if bits[1:5] == READ_CMD:
                    word = self.mem.get(addr, 0)
                    seq = OK + data_bits(word)
                    self.tx = (end + RESP_DELAY, seq)
                else:
                    try:
                        self.mem[addr] = decode_data(bits[12:57])
                    except Fail:
                        pass
                    self.busy_until = end + TAG_BUSY
        lvl = 0
        if self.tx is not None:
            start, seq = self.tx
            k = (c - start) // HALF
            if 0 <= k < 2 * len(seq):
                b = seq[k // 2]
                lvl = (1 - k % 2) if b else (k % 2)
            elif k >= 2 * len(seq):
                self.tx = None
        if lvl != self.demod:
            self.demod = lvl
            self.demod_changes.append((c, lvl))
            bench.set_in(DEMOD, lvl)


def attach(bench):
    tag = Tag()
    bench.add_net("mod", lambda b: b.pin(MOD))
    bench.add_net("drv_mod", lambda b: int(b.driven(MOD)))
    bench.devices.append(tag)
    return tag


def find_frames(ch):
    out = []
    for j in range(1, len(ch)):
        t_f, lv = ch[j]
        if lv == 0 and ch[j - 1][1] == 1 and t_f - ch[j - 1][0] >= FRAME_MIN:
            out.append((ch[j - 1][0], t_f))
    return out


def decode_frame(ch, times, levels, t_r, t_f):
    stop = t_f - t_r
    if not (STOP_MIN - 2 * EDGE_TOL <= stop <= STOP_MAX + 2 * EDGE_TOL):   # stop = two edges, each EDGE_TOL
        raise Fail(f"first field stop {stop / RF:.1f} RF, expected 48 to 100 RF")
    t0 = t_f + LOW17
    if any(t_f < t < t0 - EDGE_TOL for t in times):
        raise Fail("edge inside the 17 RF low after the stop field")
    bits, n = [], None
    while n is None or len(bits) < n:
        k = len(bits)
        bits.append(0 if lvl_at(times, levels, t0 + k * CELL + 8 * RF) else 1)
        if k == 4:
            if bits[1:5] == READ_CMD:
                n = 12
            elif bits[1:5] == WRITE_CMD:
                n = 57
            else:
                raise Fail(f"unknown command bits {bits[1:5]}")
    if bits[0] != 0:
        raise Fail("start bit not 0")
    if sum(bits[1:5]) % 2 or sum(bits[5:12]) % 2:
        raise Fail("command or address parity error")
    exp = []
    for k, b in enumerate(bits):
        if b == 0:
            exp.append((t0 + k * CELL, EDGE_TOL))
            exp.append((t0 + k * CELL + 15 * RF, EDGE_TOL))
    t_end = t0 + n * CELL
    actual = [t for t, _ in ch if t_f < t <= t_end + 1]
    if len(actual) != len(exp):
        raise Fail(f"{len(actual)} MOD edges in a frame, expected {len(exp)} (bit timing)")
    for a, (e, tol) in zip(actual, exp):
        if abs(a - e) > tol:
            raise Fail(f"MOD edge at {a - t0} clocks from frame start, expected {e - t0} (bit timing)")
    op = "write" if bits[1:5] == WRITE_CMD else "read"
    addr = sum(bits[5 + i] << i for i in range(4))
    word = decode_data(bits[12:57]) if op == "write" else None
    return {"op": op, "addr": addr, "word": word, "t_r": t_r, "t_f": t_f, "t_end": t_end, "bits": bits}


def decode_response(dch, t_after):
    ts = [t for t, _ in dch]
    lv = [v for _, v in dch]
    idx = bisect.bisect_right(ts, t_after)
    if idx >= len(ts):
        raise Fail("no tag response after the read")
    start = ts[idx] - HALF
    bits = []
    for k in range(53):
        a = lvl_at(ts, lv, start + k * RESP_BIT + 8 * RF)
        b = lvl_at(ts, lv, start + k * RESP_BIT + 24 * RF)
        if a == b:
            raise Fail("uplink Manchester violation (tag response)")
        bits.append(a)
    if bits[:8] != OK:
        raise Fail("no OK pattern in tag response")
    return decode_data(bits[8:53])


def frame_bits(t):
    """Expected reader bits of one transaction (write 57 bits, read 12 bits)."""
    if t["op"] == "write":
        return [0] + WRITE_CMD + addr_bits(t["index"]) + data_bits(t["value"])
    return [0] + READ_CMD + addr_bits(t["index"])


def readback_bits(t):
    """Bits the decoder can report for one transaction. A read frame ending in 1 (address parity 1) has no closing
    gap before the field stays on, so the decoder does not report that last bit. Only read frames are affected."""
    bits = frame_bits(t)
    if t["op"] == "read" and bits[-1] == 1:
        return bits[:-1]
    return bits


def write_carrier_view(path, ch, end):
    """Derived view for the sigrok readback. The EM4095 DEMOD side is not in the trace, so the view is the
    carrier: toggling every half RF while MOD is low (field on), constant low while MOD is high (field off).
    Gaps in the view are exactly the MOD high intervals. Timestamps in ns at F_CLK."""
    out, lvl = [(0, 0)], 0
    pts = list(ch) + [(end, None)]
    for (t0, m), (t1, _) in zip(pts, pts[1:]):
        if m == 0:
            t = t0
            while t < t1:
                lvl ^= 1
                out.append((t, lvl))
                t += RF // 2
        elif lvl != 0:
            out.append((t0, 0))
            lvl = 0
    with open(path, "w") as f:
        f.write("$timescale 1 ns $end\n$scope module chip $end\n$var wire 1 ! data $end\n"
                "$upscope $end\n$enddefinitions $end\n")
        last = None
        for c, v in out:
            if v != last:
                f.write(f"#{round(c * 1e9 / F_CLK)}\n{v}!\n")
                last = v
        f.write(f"#{round(end * 1e9 / F_CLK) + 1}\n")


def snapped_edges(ch, frames):
    """Derived view for the readback only, built from the raw trace alone (no decoded bits used). Inside each frame,
    every raw MOD edge is moved to the nearest whole-RF position counted from the frame anchor t0 = t_f + LOW17. All
    nominal edge offsets (17 RF, 32 RF cells, 15 RF pulses) are whole RF, and raw checks already bound each real edge to
    within EDGE_TOL (4 clocks) of its nominal position, far less than RF/2 = 240 clocks, so the snap is exact for
    legal waveforms and removes only the clock jitter. Reason: pd.py counts one-bit runs as int(length / 32 RF), so a
    run 1 clock short loses a bit. Edges outside frames (stop fall, idle, carrier-off) are kept unchanged."""
    out = []
    spans = [(f["t_f"], f["t_end"], f["t_f"] + LOW17) for f in frames]
    for t, v in ch:
        hit = next((t0 for t_f, t_end, t0 in spans if t_f < t <= t_end + 1), None)
        if hit is None:
            out.append((t, v))
        else:
            out.append((hit + round((t - hit) / RF) * RF, v))
    out.sort()
    dedup = []
    for t, v in out:
        if dedup and dedup[-1][0] == t:
            dedup[-1] = (t, v)
        else:
            dedup.append((t, v))
    return dedup


def check(state, bench, txns, replies, tmp):
    rec, start, tag = bench.rec, bench.setup_done, state
    if rec.level_at("drv_mod", start - 1) != 1 or any(v == 0 for c, v in rec.changes["drv_mod"] if c >= start - 1):
        raise Fail("mod not driven from setup() on")
    ch = rec.changes["mod"]
    times = [t for t, _ in ch]
    levels = [v for _, v in ch]
    frames = []
    for t_r, t_f in find_frames(ch):
        frames.append(decode_frame(ch, times, levels, t_r, t_f))
    if len(frames) != len(txns):
        raise Fail(f"{len(frames)} command frames sent, expected {len(txns)}")
    mem = {}
    for i, (t, f) in enumerate(zip(txns, frames)):
        if f["op"] != t["op"] or f["addr"] != t["index"]:
            raise Fail(f"frame {i} is {f['op']} addr {f['addr']}, expected {t['op']} addr {t['index']}")
        if t["op"] == "write":
            if f["word"] != t["value"]:
                raise Fail(f"write {t['index']} sent value 0x{f['word']:08X}, expected 0x{t['value']:08X}")
            mem[t["index"]] = t["value"]
        if i + 1 < len(frames):
            gap = frames[i + 1]["t_r"] - f["t_end"]     # from the end of this frame to the start (MOD rise) of the next
            if t["op"] == "write" and gap < TAG_BUSY:
                raise Fail("command sent while the tag is busy after a write (wait 6 ms)")
            if t["op"] == "read" and gap < RESP_DELAY + 53 * RESP_BIT:
                raise Fail("command sent before the tag answer to a read has ended")
    dch = tag.demod_changes
    if len(replies) != len(txns):
        raise Fail(f"transact returned {len(replies)} results for {len(txns)} transactions")
    for i, (t, f) in enumerate(zip(txns, frames)):
        if t["op"] != "read":
            continue
        word = decode_response(dch, f["t_end"])
        if word != mem[t["index"]]:
            raise Fail(f"tag answered 0x{word:08X}, expected 0x{mem[t['index']]:08X} (judge model)")
        if replies[i] != mem[t["index"]]:
            raise Fail(f"read of word {t['index']} returned 0x{(replies[i] or 0):08X}, expected 0x{mem[t['index']]:08X}")
    # sigrok readback on the carrier view (see write_carrier_view). A read frame ending in 1 loses that last bit
    # (see readback_bits), so the expected list is built the same way.
    # Correction 1 (rule 6): the decoder takes the carrier before the first field stop for a bit "1" when it lasts 32 to
    # 300 RF. Neither AN604010 nor the sheet limits how long the field is on before the first command. So the view starts
    # 4 RF before the first field stop, as in the spec waveform of the selftest. MOD must not move before that point.
    t_first = frames[0]["t_r"]
    if any(t < t_first and v == 1 for t, v in ch):
        raise Fail("MOD high before the first field stop")
    shift = t_first - 4 * RF
    view = [(0, 0)] + [(t - shift, v) for t, v in snapped_edges(ch, frames) if t >= t_first]
    vcd = Path(tmp) / "em4305_view.vcd"
    write_carrier_view(vcd, view, rec.end - shift)
    got = [int(t) for _, t in sigrok(vcd, "em4305", "em4305=bit_value") if t in ("0", "1")]
    exp = []
    for t in txns:
        exp += readback_bits(t)
    if got != exp:
        raise Fail(f"sigrok readback on the carrier view: {len(got)} bits, expected {len(exp)} (judge model)")


# ---------------------------------------------------------------- selftest

class FakeBench:
    def __init__(self, chip, undriven_at=None):
        self.rec = Recorder([])
        self.nets = {}
        self.devices = []
        self.setup_done = 500
        self.cycle = 0
        self.ct = [t for t, _ in chip]
        self.cl = [v for _, v in chip]
        self.undriven_at = undriven_at

    def pin(self, p):
        if p != MOD or not self.driven(p):
            return 0
        return lvl_at(self.ct, self.cl, self.cycle)

    def driven(self, p):
        return p != MOD or self.undriven_at is None or self.cycle < self.undriven_at

    def set_in(self, p, v):
        pass

    def add_net(self, name, fn):
        self.nets[name] = fn
        self.rec.names.append(name)
        self.rec.changes[name] = []
        self.rec._last[name] = None


def jit_alt(i):
    """Every bit edge 4 clocks off its grid position, alternating early and late (extreme legal jitter). Edges 0 and 1
    (stop rise and stop fall, the grid anchor) are exact: the anchor is the reference, so its own error is not a bit
    edge error."""
    if i < 2:
        return 0
    return 4 if i % 2 == 0 else -4


def jit_rand(seed):
    r = random.Random(seed)
    return lambda i: 0 if i < 2 else r.randint(-4, 4)


def chip_schedule(txns, *, flip=None, flip_ok=None, drop=None, stretch=None, stop=STOP_MIN,
                  gap_after_write=GAP_AFTER_WRITE, gap_after_read=GAP_AFTER_READ, jitter=None):
    """jitter: optional function edge_index -> clock offset applied to that edge only (not cumulative)."""
    frames = []
    for i, t in enumerate(txns):
        if i == drop:
            continue
        if t["op"] == "write":
            bits = [0] + WRITE_CMD + addr_bits(t["index"]) + data_bits(t["value"])
            if flip == i:
                bits[12 + 5] ^= 1
            if flip_ok == i:
                # data bit 5 of byte 0, with its row parity (data idx 8) and column parity (data idx 41) fixed
                bits[12 + 5] ^= 1
                bits[12 + 8] ^= 1
                bits[12 + 41] ^= 1
        else:
            bits = [0] + READ_CMD + addr_bits(t["index"])
        frames.append(bits)
    ch, t, last, n_edge = [], 1920, 0, 0
    for fi, bits in enumerate(frames):
        segs = [(stop, 1), (LOW17, 0)]
        for k, b in enumerate(bits):
            if b == 0 and stretch == (fi, k):
                segs += [(22 * RF, 1), (10 * RF, 0)]
            elif b == 0:
                segs += [(15 * RF, 1), (17 * RF, 0)]
            else:
                segs += [(32 * RF, 0)]
        for si, (dur, lv) in enumerate(segs):
            if lv != last:
                # jitter only on bit edges: segs 0 and 1 are the stop rise and stop fall (the grid anchor), kept exact
                off = jitter(n_edge) if (jitter and si >= 2) else 0
                ch.append((t + off, lv))
                n_edge += 1
                last = lv
            t += dur
        is_write = bits[1:5] == WRITE_CMD
        t += gap_after_write if is_write else gap_after_read
    return ch, t


def run_fake(txns, undriven_at=None, reply_xor=0, step=RF, **kw):
    chip, end = chip_schedule(txns, **kw)
    fb = FakeBench(chip, undriven_at)
    tag = attach(fb)
    # without jitter every chip edge and tag sample point is a multiple of RF, so stepping by RF is exact.
    # with jitter, edges are off the RF grid: step by 1 clock (the tag samples its own frame grid).
    for c in range(0, end + 2 * TAG_BUSY, step):
        fb.cycle = c
        for d in fb.devices:
            d(fb, c)
        fb.rec.log(c, **{n: f(fb) for n, f in fb.nets.items()})
    regs, replies = {}, []
    for t in txns:
        if t["op"] == "write":
            regs[t["index"]] = t["value"]
            replies.append(None)
        else:
            replies.append(regs[t["index"]] ^ reply_xor)
    return fb, tag, replies


def selftest():
    rng = random.Random(7)
    txns = transactions(rng)
    assert len(txns) >= 3 and len({repr(t) for t in txns}) == len(txns)
    cases = [
        ("spec waveform (6 ms after write, read answered by tag)", {}, "accepted"),
        ("legal: longer gap after write (10 ms)", dict(gap_after_write=600_000), "accepted"),
        ("legal: first field stop 100 RF", dict(stop=STOP_MAX), "accepted"),
        ("first field stop 40 RF (below 48 RF)", dict(stop=40 * RF), "rejected"),
        ("payload bit flipped (write 0, data bit 5), parity left wrong", dict(flip=0), "rejected"),
        ("payload bit flipped (write 0, data bit 5), parity recomputed", dict(flip_ok=0), "rejected"),
        ("missing transaction (read not sent)", dict(drop=1), "rejected"),
        ("wrong returned value (read returns value ^ 1)", dict(reply_xor=1), "rejected"),
        ("timing violation (start bit high 22 RF, spec 15 RF)", dict(stretch=(0, 0)), "rejected"),
        ("command sent 1.6 ms after write, tag busy", dict(gap_after_write=96_000), "rejected"),
        ("command sent 5.9 ms after write (next stop field would hide 0.1 ms)", dict(gap_after_write=354_000), "rejected"),
        ("command sent 0.48 ms after read, tag still answering", dict(gap_after_read=28_800), "rejected"),
        ("MOD undriven after setup", dict(undriven_at=1920), "rejected"),
        ("legal: every bit edge 4 clocks early/late, alternating (extreme jitter)", dict(jitter=jit_alt), "accepted"),
        ("legal: every bit edge 4 clocks early/late, random (seed 3)", dict(jitter=jit_rand(3)), "accepted"),
        ("edge 10 clocks late (grid tolerance 4)", dict(jitter=lambda i: 10 if i == 6 else 0), "rejected"),
        ("edge 5 clocks late (one clock past grid tolerance 4)", dict(jitter=lambda i: 5 if i == 6 else 0), "rejected"),
        ("legal: exactly 6 ms after write (spec minimum)", dict(gap_after_write=TAG_BUSY), "accepted"),
        ("legal: next frame exactly at answer end (spec minimum after read)",
         dict(gap_after_read=RESP_DELAY + 53 * RESP_BIT), "accepted"),
    ]
    ok = True
    for name, kw, want in cases:
        reply_xor = kw.pop("reply_xor", 0)
        undriven_at = kw.pop("undriven_at", None)
        step = 1 if "jitter" in kw else RF
        fb, tag, replies = run_fake(txns, undriven_at=undriven_at, reply_xor=reply_xor, step=step, **kw)
        try:
            check(tag, fb, txns, replies, Path(tempfile.mkdtemp()))
            verdict, why = "accepted", None
        except Fail as e:
            verdict, why = "rejected", str(e)
        print(f"{name} -> {verdict}" + (f": {why}" if why else ""))
        ok &= verdict == want
    # decoder-only case: the raw checks pass (legal timing, legal word) and only the sigrok readback rejects it,
    # because a write frame with 9 ones in a row is over the decoder's nogap limit. The judge never sends such a word.
    while True:
        v9 = rng.randrange(1 << 32)
        if longest_ones_run([0] + WRITE_CMD + addr_bits(txns[0]["index"]) + data_bits(v9)) == 9:
            break
    txns9 = [dict(txns[0], value=v9)] + txns[1:]
    fb, tag, replies = run_fake(txns9)
    try:
        check(tag, fb, txns9, replies, Path(tempfile.mkdtemp()))
        verdict, why = "accepted", None
    except Fail as e:
        verdict, why = "rejected", str(e)
    decoder_only = verdict == "rejected" and "sigrok readback" in why
    print(f"decoder-only: 9 ones in a row, raw checks pass -> {verdict}: {why}")
    ok &= decoder_only
    if not ok:
        raise SystemExit("selftest: unexpected verdict")
    print("selftest passed")


if __name__ == "__main__":
    selftest()
