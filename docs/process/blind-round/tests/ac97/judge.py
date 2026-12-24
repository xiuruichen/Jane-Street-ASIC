"""Blind round, protocol ac97: Intel AC'97 rev 2.3 AC-link, controller side, with a codec model.

Spec: Intel/Audio Codec '97 Component Specification, Revision 2.3: section 4.2 (BIT_CLK from the codec), section 4.3
(output frame: Figure 10, slot 0 TAG bits 15..0, slot 1 command address, slot 2 command data), section 4.4 (input frame,
codec ready bit 15, status address echo, status data), section 4.5.3 (read data in the next input frame), section 9.2.3
and Tables 56 and 57 (output valid delay tco max 15 ns from BIT_CLK rising edge, input setup and hold 10 ns about the
falling edge).
Pins: P0 BIT_CLK (input, from the codec model), P1 SYNC (output), P2 SDATA_OUT (output), P3 SDATA_IN (input).
Clock 60 MHz: BIT_CLK period 625/128 clocks (about 4.88 clocks); a frame is 256 BIT_CLK cycles = 1250 clocks exactly.
"""
import bisect
import random
import tempfile
from pathlib import Path

from harness import Fail
from lyrebird.trace import Recorder, sigrok, write_vcd

MAX_CLKS = 1_000_000        # choice of this round: run cap counted from clock 0, so it includes setup() (program load over SPI)
TAIL = 4_000                # choice of this round: idle time after the last transaction
BCLK, SYNC, SDOUT, SDIN = 0, 1, 2, 3   # pins P0-P3
FRAME_BITS = 256            # AC-link frame, Figure 10
TAG_HIGH = 16               # SYNC high for the tag phase, section 4.3
DECODER = "ac97:sync=sync:clk=bclk:out=sdout:in=sdin"


def bclk_level(c):
    """BIT_CLK level at clock c: 12.288 MHz from 60 MHz (half period 625/256 clocks)."""
    return (c * 256 // 625) & 1


def bits(value, n):
    return [(value >> (n - 1 - i)) & 1 for i in range(n)]


def toint(bs):
    v = 0
    for b in bs:
        v = (v << 1) | b
    return v


LEAD = FRAME_BITS * 625 // 128      # 1250 clocks = one frame = 256 BIT_CLK cycles, so the BIT_CLK pattern is unchanged


def lead_in_view(rec, names, lead):
    """Derived view for the readback only. SYNC, SDATA_OUT and SDATA_IN are shifted later by ``lead`` clocks (one
    frame, 1250 clocks = 256 BIT_CLK cycles, so each shifted edge stays on the BIT_CLK grid). BIT_CLK is not shifted:
    its 625/128 pattern runs over the first ``lead`` clocks and then the recorded BIT_CLK edges repeat, shifted by
    ``lead``. So the decoder has BIT_CLK falling edges with SYNC low before the first SYNC rise. Shifting BIT_CLK as
    well (an earlier version) left no such falling edge and dropped frame 0. The raw checks use the unshifted trace."""
    v = Recorder(names)
    v.end = rec.end + lead
    for n in names:
        if n == "bclk":
            out = [(0, 0)] + [(c, bclk_level(c)) for c in range(1, lead)
                              if bclk_level(c) != bclk_level(c - 1)]
            for c, x in rec.changes[n]:
                if x != out[-1][1]:
                    out.append((c + lead, x))
        else:
            out = [(0, 0)]
            for c, x in rec.changes[n]:
                if x != out[-1][1]:
                    out.append((c + lead, x))
        v.changes[n] = out
    return v


def slot_texts(b):
    """Hex text of each slot of one 256-bit frame: slot 0 is 16 bits, slots 1 to 12 are 20 bits each."""
    out = ["%04x" % toint(b[0:16])]
    for k in range(1, 13):
        s = 16 + 20 * (k - 1)
        out.append("%05x" % toint(b[s:s + 20]))
    return out


def transactions(rng):
    a, b = rng.sample(range(2, 128, 2), 2)
    va, vb = rng.randrange(1 << 16), rng.randrange(1 << 16)
    return [
        {"op": "write", "index": a, "value": va},
        {"op": "read", "index": a},
        {"op": "write", "index": b, "value": vb},
        {"op": "read", "index": b},
    ]


class Codec:
    """AC-link codec: BIT_CLK source. Samples SYNC and SDATA_OUT on BIT_CLK falling edges. Drives SDATA_IN on rising
    edges, aligned to the frame that the controller's first SYNC pulse starts. Before alignment SDATA_IN is held at
    1 (codec ready). Timing per spec 4.3 (lines 1518-1524): SYNC rises on BIT_CLK rising edge R0, the codec samples
    it on the next falling edge F0; the first output bit (slot 0 bit 15 position 0, valid frame) is driven on R1 and
    sampled on F1, so output bit i is sampled on F(i+1); input bit i is driven on R(i+1)."""

    def __init__(self):
        self.regs = {}
        self.prev = 0
        self.prev_sync = 0
        self.bits = []            # output frame being captured (F1..F256 after alignment)
        self.aligned = False
        self.pos = 0              # BIT_CLK cycle index within the frame, valid after alignment
        self.in_bits = None       # input frame being driven
        self.pending = None       # register index read in the previous output frame
        self.frames_out = []      # complete output frames, as bit lists
        self.frames_in = []       # input frames generated (the last one may be incomplete)
        self.cmds = []            # (rw, index, data, slot2_valid)
        self.tag_err = []

    def __call__(self, bench, c):
        lvl = bclk_level(c)
        bench.set_in(BCLK, lvl)                         # the codec drives BIT_CLK on pin P0
        if lvl and not self.prev:                       # rising edge: launch SDATA_IN bit
            bit = 1
            if self.aligned:
                self.pos = (self.pos + 1) % FRAME_BITS
                if self.pos == 0:
                    self.in_bits = self._input_frame()
                    self.frames_in.append(self.in_bits)
                bit = self.in_bits[self.pos]
            bench.set_in(SDIN, bit)
        if self.prev and not lvl:                       # falling edge: sample
            s, d = bench.pin(SYNC), bench.pin(SDOUT)
            if not self.aligned:
                if s and not self.prev_sync:            # first SYNC-high sample (F0): carries no data bit
                    self.aligned = True
                    self.pos = FRAME_BITS - 1           # the next rising edge (R1) drives input bit 0
            else:
                self.bits.append(d)                     # output bit i is sampled on falling edge F(i+1)
                if len(self.bits) == FRAME_BITS:
                    self._frame(self.bits)
                    self.bits = []
            self.prev_sync = s
        self.prev = lvl

    def _input_frame(self):
        f = [0] * FRAME_BITS
        f[0] = 1                                        # slot 0 bit 15: codec ready
        if self.pending is not None:
            f[1] = 1                                    # slot 0 bit 14: slot 1 valid
            f[2] = 1                                    # slot 0 bit 13: slot 2 valid
            f[17:24] = bits(self.pending, 7)            # slot 1 bits 18:12: status address echo
            f[36:52] = bits(self.regs.get(self.pending, 0), 16)   # slot 2 bits 19:4: status data
        return f

    def _frame(self, b):
        self.frames_out.append(b)
        self.pending = None
        if b[1] and not b[0]:
            self.tag_err.append("output frame has slot 1 tagged valid with the valid-frame bit (bit 15) at 0")
        if b[1]:                                        # slot 1 tagged valid
            rw = b[16]
            idx = toint(b[17:24])
            if rw:
                self.cmds.append((1, idx, 0, b[2]))
                self.pending = idx
            else:
                data = toint(b[36:52])
                self.cmds.append((0, idx, data, b[2]))
                self.regs[idx] = data


def attach(bench):
    codec = Codec()
    bench.add_net("bclk", lambda b: (b.ext_uio >> BCLK) & 1)
    bench.add_net("sync", lambda b: b.pin(SYNC))
    bench.add_net("sdout", lambda b: b.pin(SDOUT))
    bench.add_net("sdin", lambda b: (b.ext_uio >> SDIN) & 1)
    bench.add_net("drv_sync", lambda b: int(b.driven(SYNC)))
    bench.add_net("drv_sdout", lambda b: int(b.driven(SDOUT)))
    bench.devices.append(codec)
    return codec


def check(state, bench, txns, replies, tmp):
    rec, start, codec = bench.rec, bench.setup_done, state
    for n in ("drv_sync", "drv_sdout"):
        if rec.level_at(n, start - 1) != 1 or any(v == 0 for c, v in rec.changes[n] if c >= start - 1):
            raise Fail(f"{n[4:]} not driven from setup() on")
    bc = rec.changes["bclk"]
    btimes = [t for t, _ in bc]
    rises = [t for t, l in bc if l == 1]
    # 1. output valid delay, controller outputs (Table 56: tco max 15 ns from the BIT_CLK rising edge).
    #    The bench generates BIT_CLK on the 60 MHz grid, so a rising edge is exactly one clock. 15 ns is 0.9 clock:
    #    a change must be on the rising-edge clock itself. One clock later is 16.7 ns, which fails.
    for name in ("sync", "sdout"):
        for c, v in rec.changes[name]:
            if c < start:
                continue
            i = bisect.bisect_right(rises, c) - 1
            if i < 0:
                raise Fail(f"{name} changed at clock {c} before any BIT_CLK rising edge")
            if c != rises[i]:
                raise Fail(f"{name} changed at clock {c}, {c - rises[i]} clock(s) after the BIT_CLK rising edge at "
                           f"{rises[i]} (tco max 15 ns = 0.9 clock: change on the rising-edge clock)")
    if codec.tag_err:
        raise Fail(codec.tag_err[0])
    # 2. SYNC: one frame per 256 BIT_CLK cycles, high for 16 cycles
    sy = [(c, v) for c, v in rec.changes["sync"] if c >= start]
    srise = [c for c, v in sy if v == 1]
    sfall = [c for c, v in sy if v == 0]
    if len(srise) < 2:
        raise Fail("SYNC frames not seen")
    for a, b in zip(srise, srise[1:]):
        n = bisect.bisect_right(rises, b) - bisect.bisect_right(rises, a)
        if n != FRAME_BITS:
            raise Fail(f"SYNC frames {n} BIT_CLK cycles apart, expected {FRAME_BITS} (48 kHz)")
    for a in srise:
        f = next((x for x in sfall if x > a), None)
        if f is None:
            continue
        n = bisect.bisect_right(rises, f) - bisect.bisect_right(rises, a)
        if n != TAG_HIGH:
            raise Fail(f"SYNC high for {n} BIT_CLK cycles, expected {TAG_HIGH}")
    # 3. command frames as the codec saw them
    regs, exp, exp_val = {}, [], []
    for t in txns:
        if t["op"] == "write":
            regs[t["index"]] = t["value"]
            exp.append((0, t["index"], t["value"]))
            exp_val.append(None)
        else:
            exp.append((1, t["index"], 0))
            exp_val.append(regs[t["index"]])
    got = [(rw, idx, data) for rw, idx, data, _ in codec.cmds]
    if got != exp:
        raise Fail(f"command frames {got} do not match expected {exp}")
    for rw, idx, data, v2 in codec.cmds:
        if rw == 0 and v2 != 1:
            raise Fail(f"write to {idx:02X}h: slot 2 not tagged valid")
    # 4. read data returned by transact
    if len(replies) != len(txns):
        raise Fail(f"transact returned {len(replies)} results for {len(txns)} transactions")
    for t, want, got_r in zip(txns, exp_val, replies):
        if want is not None and got_r != want:
            raise Fail(f"read of {t['index']:02X}h returned 0x{(got_r or 0):04X}, expected 0x{want:04X}")
    # 5. sigrok readback: the decoder's slot values for both directions must equal the frames that the codec captured
    #    (SDATA_OUT) and generated (SDATA_IN), frame by frame. Only complete frames are compared.
    F = len(codec.frames_out)
    if F < 2 or len(codec.frames_in) < F:
        raise Fail(f"only {F} complete output frames, need at least 2")
    vcd = Path(tmp) / "ac97.vcd"
    write_vcd(vcd, lead_in_view(rec, ["bclk", "sync", "sdout", "sdin"], LEAD), names=["bclk", "sync", "sdout", "sdin"],
              real=True)
    want_out = [t for f in codec.frames_out for t in slot_texts(f)]
    want_in = [t for f in codec.frames_in[:F] for t in slot_texts(f)]
    got_out = [t for _, t in sigrok(vcd, DECODER, "ac97=slot-out-raw")]
    got_in = [t for _, t in sigrok(vcd, DECODER, "ac97=slot-in-raw")]
    for label, got_l, want_l in (("SDATA_OUT", got_out, want_out), ("SDATA_IN", got_in, want_in)):
        for i, (g, w) in enumerate(zip(got_l, want_l)):
            if g != w:
                raise Fail(f"sigrok ac97 decoder {label} slot {i % 13} of frame {i // 13}: read {g}, expected {w}")
        if len(got_l) < len(want_l):
            raise Fail(f"sigrok ac97 decoder {label}: {len(got_l)} slot values, expected at least {len(want_l)}")


# ---------------------------------------------------------------- selftest

class FakeBench:
    """Stands in for Bench: pins come from a scripted chip, the codec model runs on the same clock."""

    def __init__(self):
        self.rec = Recorder([])
        self.nets = {}
        self.devices = []
        self.setup_done = 10
        self.cycle = 0
        self.uio = 0
        self.oe = 0
        self.ext_uio = 0

    def set_in(self, p, v):
        self.ext_uio = (self.ext_uio & ~(1 << p)) | ((v & 1) << p)

    def pin(self, p):
        return (self.uio >> p) & 1 if (self.oe >> p) & 1 else 0

    def driven(self, p):
        return bool((self.oe >> p) & 1)

    def add_net(self, name, fn):
        self.nets[name] = fn
        self.rec.names.append(name)
        self.rec.changes[name] = []
        self.rec._last[name] = None


def frame_bits_for(cmd):
    b = [0] * FRAME_BITS
    b[0] = 1                                        # valid frame / codec ready
    if cmd is not None:
        rw, idx, data = cmd
        b[1] = 1
        b[16] = rw
        b[17:24] = bits(idx, 7)
        if rw == 0:
            b[2] = 1
            b[36:52] = bits(data, 16)
    return b


def run_fake(txns, *, flip=None, drop=None, wrong_reply=False, delay=0, period=FRAME_BITS, undriven_at=None,
             extra_idle=0):
    """Scripted chip: one command frame per transaction, idle frames around them. Outputs change ``delay`` clocks
    after each BIT_CLK rising edge. ``period`` sets the frame length in BIT_CLK cycles."""
    fb = FakeBench()
    codec = attach(fb)
    frames = [frame_bits_for(None)]
    fidx = {}                                       # transaction number -> AC-link frame index of its command
    for i, t in enumerate(txns):
        if i == drop:
            continue
        cmd = (0, t["index"], t["value"]) if t["op"] == "write" else (1, t["index"], 0)
        b = frame_bits_for(cmd)
        if flip is not None and flip == len(frames) and t["op"] == "write":
            b[36 + 15 - 3] ^= 1                     # data bit 3
        fidx[i] = len(frames)
        frames.append(b)
    frames += [frame_bits_for(None)] * (2 + extra_idle)
    total = (len(frames) + 2) * FRAME_BITS * 5 + 2000
    rises = [c for c in range(total) if bclk_level(c) and not bclk_level(c - 1)]
    tk = [r + delay for r in rises]
    ptr = 0
    nr = -1                                         # index of the latest BIT_CLK rise seen by the chip's sampling
    samp = {}
    rise_set = set(rises)
    for c in range(total):
        if c in rise_set:
            nr += 1
        while ptr < len(tk) and tk[ptr] <= c:
            ptr += 1
        k = ptr - 1
        s = d = 0
        if k >= 0:
            s = int(k % period < TAG_HIGH)
            if k >= 1:                                  # bit i is presented on the rise after SYNC rise +i
                f, pos = divmod(k - 1, period)
                d = frames[f][pos] if f < len(frames) else 0
        fb.cycle = c
        fb.uio = (s << SYNC) | (d << SDOUT)
        fb.oe = (1 << SYNC) | (1 << SDOUT)
        if undriven_at is not None and c >= undriven_at:
            fb.oe &= ~(1 << SDOUT)
        for dev in fb.devices:
            dev(fb, c)
        if c >= 1 and bclk_level(c - 1) and not bclk_level(c) and nr >= 1:
            # falling edge after rise nr: input bit p of AC-link frame f is sampled after rise 256 f + p + 1
            f, p = divmod(nr - 1, FRAME_BITS)
            samp[(f, p)] = (fb.ext_uio >> SDIN) & 1
        fb.rec.log(c, **{n: f_(fb) for n, f_ in fb.nets.items()})
    regs, replies = {}, []
    for i, t in enumerate(txns):
        if t["op"] == "write":
            regs[t["index"]] = t["value"]
            replies.append(None)
        else:
            if i in fidx:                           # read data = slot 2 bits 19:4 of the next input frame, as sampled
                f = fidx[i] + 1
                v = toint([samp.get((f, p), 0) for p in range(36, 52)])
            else:
                v = regs[t["index"]]
            replies.append(v ^ 0x0100 if wrong_reply else v)
    return fb, codec, replies


def run_case(txns, **kw):
    fb, codec, replies = run_fake(txns, **kw)
    try:
        check(codec, fb, txns, replies, Path(tempfile.mkdtemp()))
        return "accepted", None
    except Fail as e:
        return "rejected", str(e)


def selftest():
    rng = random.Random(5)
    txns = transactions(rng)
    txns2 = transactions(random.Random(9))
    assert len(txns) >= 3 and len({repr(t) for t in txns}) == len(txns)
    cases = [
        ("spec waveform (outputs change on the BIT_CLK rising-edge clock)", txns, dict(delay=0), "accepted"),
        ("legal variant: other transactions, 2 extra idle frames", txns2, dict(extra_idle=2), "accepted"),
        ("outputs change 1 clock after the rising edge (16.7 ns, over tco max 15 ns)", txns, dict(delay=1), "rejected"),
        ("outputs change 1 clock before the rising edge (before tco starts)", txns, dict(delay=-1), "rejected"),
        ("payload bit flipped (write 2, data bit 3)", txns, dict(flip=3), "rejected"),
        ("missing transaction (write 2 not sent)", txns, dict(drop=2), "rejected"),
        ("wrong returned value (read returns value ^ 0x0100)", txns, dict(wrong_reply=True), "rejected"),
        ("outputs change after the falling edge (3 clocks after rise)", txns, dict(delay=3), "rejected"),
        ("frame 255 BIT_CLK cycles", txns, dict(period=255), "rejected"),
        ("SDATA_OUT undriven after setup", txns, dict(undriven_at=2000), "rejected"),
    ]
    ok = True
    for name, tx, kw, want in cases:
        verdict, why = run_case(tx, **kw)
        print(f"{name} -> {verdict}" + (f": {why}" if why else ""))
        ok &= verdict == want
    if not ok:
        raise SystemExit("selftest: unexpected verdict")
    print("selftest passed")


if __name__ == "__main__":
    selftest()
