"""S/PDIF transmitter firmware (``spdif_tx.pasm`` + ``spdif_line.pasm``) against an independent IEC 60958 decoder.

Oracle: ``decode`` works from the edge timestamps of the line only. It quantises every pulse to half-cells of the
nominal 3.072 MHz x 2 grid (checking the width to one clk), finds the three preambles B, M and W (the only places
where biphase-mark is violated), then reads every subframe as IEC 60958-1 defines it: a transition at every cell
start, a second transition in the middle of a 1 cell, 24-bit sample LSB first, V, U, C, P, even parity over bits
4..31. The channel status bits (C of the left subframes, one block of 192) are decoded to the consumer format and
the sampling frequency code. The frame period must be 1250 clks (48.000 kHz) within one clk of drift over the
whole run. The sigrok ``spdif`` decoder reads the same trace as a second opinion.
"""
import random

import pytest

from fw_helpers import Bench, build, fw_source
from lyrebird.asm import assemble
from lyrebird.trace import F_CLK, have_sigrok, sigrok, write_vcd

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
HALF = F_CLK / 6_144_000               # clks per half-cell
FRAME_CLKS = 1250
PREAMBLES = {"B": (1, 1, 1, 0, 1, 0, 0, 0), "M": (1, 1, 1, 0, 0, 0, 1, 0), "W": (1, 1, 1, 0, 0, 1, 0, 0)}
CODE = {"M": 0, "B": 1, "W": 2}
# consumer, PCM, no copyright, 48 kHz (IEC 60958-3 byte 3 bits 0..3 = 0010), 24-bit word length
CHANNEL_STATUS = bytes([0x04, 0x00, 0x00, 0x02, 0x0B]) + bytes(19)


def cs_bit(frame: int) -> int:
    k = frame % 192
    return (CHANNEL_STATUS[k // 8] >> (k % 8)) & 1


def host_words(frames, first_frame=0):
    """TX words for ``frames`` = [(left, right)]: preamble code, sample, V = 0, U = 0, C."""
    words = []
    for i, (left, right) in enumerate(frames):
        n = first_frame + i
        c = cs_bit(n)
        words.append((CODE["B"] if n % 192 == 0 else CODE["M"]) | left << 2 | c << 28)
        words.append(CODE["W"] | right << 2 | c << 28)
    return words


def run_stream(frames, tx_source=None, line_source=None, ring=128):
    tx = build("spdif_tx.pasm") if tx_source is None else assemble(tx_source)
    line = build("spdif_line.pasm") if line_source is None else assemble(line_source)
    b = Bench()
    b.add_net("spdif", lambda b: b.pin(0))
    b.load(0, tx, tx_ring=(0, ring), rx_dest=1)
    b.load(1, line)
    words = host_words(frames)
    pos = min(ring, len(words))
    b.host.tx_push(0, words[:pos])
    b.host.start(3)
    elapsed = 0
    while pos < len(words):
        b.run(10_000)
        elapsed += 10_000
        n = min(16, len(words) - pos)            # 16 words are 8 frames = 10000 clks of line time
        b.host.tx_push(0, words[pos:pos + n])
        pos += n
    b.run(max(0, len(frames) * FRAME_CLKS + 8000 - elapsed))
    return b


# ---- the oracle -----------------------------------------------------------------------------
def half_cells(changes):
    """Half-cell levels from the edge list, with a check that every pulse is a whole number of half-cells."""
    edges = [(c, v) for c, v in changes]
    # the recorder logs the initial level first; keep real transitions only
    trans = [(c, v) for (c, v), (_, pv) in zip(edges[1:], edges) if v != pv]
    bits, times = [], []
    for (c0, v0), (c1, _) in zip(trans, trans[1:]):
        k = round((c1 - c0) / HALF)
        assert 1 <= k <= 3, f"pulse of {c1 - c0} clks is not 1..3 half-cells"
        assert abs((c1 - c0) - k * HALF) <= 1.01, f"pulse of {c1 - c0} clks off the half-cell grid"
        bits += [v0] * k
        times += [c0 + j * HALF for j in range(k)]
    return times, bits


def decode(changes):
    """Subframes [(preamble, sample, v, u, c, p, start_clk)] from the line edges."""
    times, bits = half_cells(changes)
    assert times, "no activity on the line"
    subframes = []
    pos = 0
    while pos + 64 <= len(bits):
        win = bits[pos:pos + 8]
        inv = win[0] == 0
        norm = tuple(b ^ 1 if inv else b for b in win)
        names = [n for n, p in PREAMBLES.items() if p == norm]
        assert names, f"no preamble at half-cell {pos}: {win}"
        level = bits[pos + 7]
        sample, flags = 0, []
        for i in range(4, 32):
            h1, h2 = bits[pos + 2 * i], bits[pos + 2 * i + 1]
            assert h1 != level, f"no transition at the start of cell {i} (subframe at half-cell {pos})"
            val = int(h1 != h2)
            level = h2
            if i < 28:
                sample |= val << (i - 4)
            else:
                flags.append(val)
        ones = sum(1 for i in range(4, 32) if bits[pos + 2 * i] != bits[pos + 2 * i + 1])
        assert ones % 2 == 0, f"odd parity in the subframe at half-cell {pos}"
        v, u, c, p = flags
        subframes.append((names[0], sample, v, u, c, p, round(times[pos])))
        pos += 64
    return subframes


def check_stream(subs, frames):
    """Everything the oracle knows about a correct transmission of ``frames``."""
    assert len(subs) >= 2 * len(frames) - 2, (len(subs), len(frames))
    n_frames = len(subs) // 2
    for n in range(n_frames):
        (pl, left, vl, ul, cl, _, tl), (pr, right, vr, ur, cr, _, tr) = subs[2 * n], subs[2 * n + 1]
        want = "B" if n % 192 == 0 else "M"
        assert pl == want, (n, pl, want)
        assert pr == "W", (n, pr)
        assert (left, right) == frames[n], (n, hex(left), hex(right), frames[n])
        assert (vl, ul, vr, ur) == (0, 0, 0, 0)
        assert cl == cr == cs_bit(n), (n, cl, cr)
    # frame period: 1250 clks without accumulated drift
    t0 = subs[0][6]
    for n in range(n_frames):
        assert abs(subs[2 * n][6] - (t0 + n * FRAME_CLKS)) <= 2, (n, subs[2 * n][6] - t0 - n * FRAME_CLKS)
        assert abs(subs[2 * n + 1][6] - (t0 + n * FRAME_CLKS + FRAME_CLKS // 2)) <= 2, n
    return n_frames


def channel_status(subs):
    """Decoded channel status block: the C bit of the left subframes of the first 192 frames."""
    bits = [subs[2 * n][4] for n in range(min(192, len(subs) // 2))]
    return bytes(sum(b << i for i, b in enumerate(bits[8 * k:8 * k + 8])) for k in range(len(bits) // 8))


def make_frames(n, seed=7):
    rnd = random.Random(seed)
    special = [(0x000000, 0xFFFFFF), (0xFFFFFF, 0x000000), (0x800000, 0x000001), (0x555555, 0xAAAAAA),
               (0x7FFFFF, 0x800001), (0x000000, 0x000000), (0xFFFFFF, 0xFFFFFF)]
    return special + [(rnd.getrandbits(24), rnd.getrandbits(24)) for _ in range(n - len(special))]


# ---- tests ----------------------------------------------------------------------------------
def test_full_block_and_second_block_start():
    frames = make_frames(196)
    b = run_stream(frames)
    assert not b.chip.wr_err
    subs = decode(b.rec.changes["spdif"])
    n = check_stream(subs, frames)
    assert n >= 194
    cs = channel_status(subs)
    assert cs[:5] == CHANNEL_STATUS[:5], cs.hex()
    assert cs[0] & 1 == 0 and cs[3] & 0x0F == 0x02                     # consumer format, 48 kHz code


def test_all_special_samples_and_both_line_states():
    frames = make_frames(12)
    b = run_stream(frames)
    subs = decode(b.rec.changes["spdif"])
    assert check_stream(subs, frames) >= 10
    assert {s[0] for s in subs} == {"B", "M", "W"}


@needs_sigrok
def test_sigrok_spdif_decoder(tmp_path):
    frames = make_frames(24)
    b = run_stream(frames)
    start = b.rec.changes["spdif"][1][0] - 1      # the decoder measures its first pulse from the file start
    vcd = tmp_path / "spdif.vcd"
    write_vcd(vcd, b.rec, ["spdif"], f_clk=F_CLK, real=False, start=start)
    audio = sigrok(vcd, "spdif", "spdif=samples")
    got = [int(t.split("0x")[1], 16) for _, t in audio]
    sent = [x for lr in frames for x in lr]
    # the decoder drops the first subframe while it recovers the clock
    assert len(got) >= 40 and got == sent[1:1 + len(got)], (got[:6], sent[:6])
    pre = [t.split()[-1] for _, t in sigrok(vcd, "spdif", "spdif=preamble")]
    assert pre[:6] == ["W", "M", "W", "M", "W", "M"], pre[:6]
    chan = [int(t.split(": ")[1]) for _, t in sigrok(vcd, "spdif", "spdif=chan_stat")]
    assert chan == [cs_bit((i + 1) // 2) for i in range(len(chan))], chan[:12]
    assert all("V" in t for _, t in sigrok(vcd, "spdif", "spdif=validity"))


# ---- planted faults -------------------------------------------------------------------------
FAULTS = {
    "M preamble pattern wrong": ("    set x, 0xE2                     ; 1110 0010", "    set x, 0xE3                     ; 1110 0010", "tx"),
    "W preamble pattern wrong": ("    set x, 0xE4                     ; 1110 0100", "    set x, 0xE2                     ; 1110 0100", "tx"),
    "B preamble pattern wrong": ("    set x, 0xE8                     ; 1110 1000", "    set x, 0xE4                     ; 1110 1000", "tx"),
    "parity forced to 1": ("par_b:                              ; P = 0 brings the line low\n    in null, 2",
                           "par_b:                              ; P = 0 brings the line low\n    in y, 1\n    in null, 1", "tx"),
    "parity never matches (state A)": ("par_a:                              ; P = 1 keeps the line low\n    in y, 1\n    in null, 1",
                                       "par_a:                              ; P = 1 keeps the line low\n    in null, 2", "tx"),
    "a 1 loses its mid-cell transition": ("    in null, 1                      ; a 1 toggles again: low, state stays",
                                          "    in y, 1                         ; a 1 toggles again: low, state stays", "tx"),
    "sample shifted one bit": ("    out x, 2                        ; preamble code",
                               "    out x, 2                        ; preamble code\n    out null, 1", "tx"),
    "divider too slow": ("    div=9.765625", "    div=9.828125", "line"),
    "divider too fast": ("    div=9.765625", "    div=9.703125", "line"),
}


def test_good_firmware_passes_the_fault_scenario():
    frames = make_frames(10)
    b = run_stream(frames, tx_source=fw_source("spdif_tx.pasm"), line_source=fw_source("spdif_line.pasm"))
    assert check_stream(decode(b.rec.changes["spdif"]), frames) >= 8


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new, which = FAULTS[name]
    tx, line = fw_source("spdif_tx.pasm"), fw_source("spdif_line.pasm")
    src = tx if which == "tx" else line
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    frames = make_frames(12)
    try:
        b = run_stream(frames, tx_source=bad if which == "tx" else tx, line_source=bad if which == "line" else line)
        check_stream(decode(b.rec.changes["spdif"]), frames)
        ok = True
    except Exception:
        ok = False
    assert not ok, name
