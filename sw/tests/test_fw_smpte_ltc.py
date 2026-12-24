"""SMPTE 12M linear time code transmitter (``smpte_ltc.pasm``), checked by a decoder that sees only the pin.

From SMPTE 12M-1-2008, section 9 and tables 2, 3 and 5: 80 bits per frame, bit 0 first; biphase mark (an edge
at the start of every cell, a second one in the middle of a one); BCD digits least significant bit first; sync
word in bits 64 to 79; the polarity correction bit makes the number of zeros in the codeword even, so that every
codeword starts with the same edge.
"""
import pytest

from fw_helpers import Bench, build, fw_source, ticks_clks
from lyrebird.asm import assemble

TICK = 4                        # clks per tick in most tests, to keep them short; real rates are tested below
HALF = 25                       # ticks
SYNC = "0011111111111101"
UNITS_TENS = {"ff": (0, 4, 8, 2), "ss": (16, 4, 24, 3), "mm": (32, 4, 40, 3), "hh": (48, 4, 56, 2)}
USER = (4, 12, 20, 28, 36, 44, 52, 60)


def codeword(hh, mm, ss, ff, user=0, drop=0, colour=0, polarity=27):
    """Bits 0 to 63 as the host sends them (an integer, bit 0 = first bit)."""
    v = drop << 10 | colour << 11
    for name, val in (("hh", hh), ("mm", mm), ("ss", ss), ("ff", ff)):
        u, _, t, _ = UNITS_TENS[name]
        v |= val % 10 << u | val // 10 << t
    for i, pos in enumerate(USER):
        v |= (user >> 4 * i & 15) << pos
    zeros = 63 - bin(v).count("1")          # bits 0 to 63 without the polarity bit
    return v | (zeros & 1) << polarity


def simulate(codewords, src=None, tick=TICK):
    prog = assemble(src or fw_source("smpte_ltc.pasm"), defines={"TICK_CLKS": tick})
    n = int(8000 + (80 * len(codewords) + 1) * 2 * HALF * tick)
    b = Bench()
    b.add_net("ltc", lambda bb: bb.pin(14))
    b.load(0, prog, tx_ring=(0, 64))
    b.host.tx_push(0, [w for c in codewords for w in (c & 0xFFFFFFFF, c >> 32)])
    b.host.start(1)
    b.run(n)
    edges, level = [], 0
    for clk, v in b.rec.changes["ltc"]:
        if v != level:
            edges.append(clk)
            level = v
    return edges


def decode(edges, half, tol=0):
    """Bit string. Every edge must lie within ``tol`` clks of a multiple of half a cell after the first edge."""
    grid = set()
    for e in edges:
        k = round((e - edges[0]) / half)
        if abs(e - edges[0] - k * half) > tol:
            raise ValueError(f"edge {e} is off the grid")
        grid.add(k)
    cells = max(grid) // 2 + 1
    if any(2 * k not in grid for k in range(cells)):
        raise ValueError("a cell without an edge at its start")
    return "".join(str(int(2 * k + 1 in grid)) for k in range(cells))


def fields(bits):
    def num(pos, n):
        return int(bits[pos:pos + n][::-1], 2)
    out = [num(u, un) + 10 * num(t, tn) for u, un, t, tn in (UNITS_TENS[k] for k in ("hh", "mm", "ss", "ff"))]
    return (*out, sum(num(p, 4) << 4 * i for i, p in enumerate(USER)), int(bits[10]), int(bits[11]))


FRAMES = [(12, 34, 56, 5, 0x12345678, 0, 1), (23, 59, 59, 29, 0xFFFFFFFF, 1, 0), (0, 0, 0, 0, 0, 0, 0)]


def check(edges, frames=FRAMES, half=HALF * TICK, tol=0):
    bits = decode(edges, half, tol)
    words = [bits[i:i + 80] for i in range(0, 80 * len(frames), 80)]
    if [w[64:] for w in words] != [SYNC] * len(frames):
        raise ValueError("sync word")
    if [fields(w) for w in words] != list(frames):
        raise ValueError("fields")
    for i, w in enumerate(words):
        if w.count("0") % 2:
            raise ValueError("polarity")
        start = edges[0] + 160 * i * half
        if sum(e < start - tol for e in edges) % 2:
            raise ValueError("codeword starts with a falling edge")


def test_time_flags_user_bits_sync_word_and_polarity():
    check(simulate([codeword(*f) for f in FRAMES]))


def test_25_frames_per_second_uses_bit_59_for_the_polarity():
    words = [codeword(*f, polarity=59) for f in FRAMES]
    assert words != [codeword(*f) for f in FRAMES]
    check(simulate(words))


# Table of section 9: 1 / (80 x frame rate).
@pytest.mark.parametrize("tick,num,den", [(500, 30, 1), (500.5, 30000, 1001), (600, 25, 1), (625, 24, 1),
                                          (625.625, 24000, 1001)])
def test_every_frame_rate_is_exact(tick, num, den):
    prog = assemble(fw_source("smpte_ltc.pasm"), defines={"TICK_CLKS": tick})
    assert ticks_clks(prog) * 2 * HALF * 80 * num == 60_000_000 * den


def test_first_codeword_at_29_97_frames_per_second():
    assert build("smpte_ltc.pasm").config.div_int == 500
    check(simulate([codeword(*FRAMES[0])], tick=500.5), FRAMES[:1], half=HALF * 500.5, tol=1)


FAULTS = {
    "MSB first": ("out_shift_right=1", "out_shift_right=0"),
    "biphase space": ("jmp !x zero", "jmp x-- zero"),
    "sync word reversed": ("0xBFFC", "0x3FFD"),
    "sync word one bit short": ("set y, 15", "set y, 14"),
    "63 data bits": ("set y, 63", "set y, 62"),
    "second edge 4 % early": ("isr [19]", "isr [18]"),
    "cell 2 % long at the codeword": ("jmp codeword [1]", "jmp codeword [2]"),
    "cell 2 % long at the sync word": ("set y, 15", "set y, 15 [1]"),
    "NRZ": ("    mov isr, ~isr\n    mov pins, isr [19]", "    nop\n    mov pins, isr [19]"),
}


@pytest.mark.parametrize("name", FAULTS)
def test_faults_in_the_program_are_seen(name):
    old, new = FAULTS[name]
    src = fw_source("smpte_ltc.pasm")
    assert src.count(old) == 1
    with pytest.raises((ValueError, IndexError)):
        check(simulate([codeword(*f) for f in FRAMES], src=src.replace(old, new)))


def test_wrong_polarity_bit_from_the_host_is_seen():
    with pytest.raises(ValueError, match="polarity"):
        check(simulate([codeword(*f) ^ 1 << 27 for f in FRAMES]))
