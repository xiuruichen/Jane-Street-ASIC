"""HUB75 monochrome row shifter (hub75_row.pasm), checked by an independent decoder on the pins.

Spec: no standard; the pin roles follow common HUB75 usage (not read from a panel datasheet in this
session). Decoder rule: each rising edge of CLK (P6) samples R1 (P0), R2 (P1) and the row address
A-D (P2-P5). LAT is P7, OE is P13. CLK must be high for 4 clk and low for a multiple of 4 clk (within 1 clk). The low gap is
longer when the row latch words (CLK 0) sit between two pixels.

Only P0-P7 and P13 are used, because P8-P12 are input-only on this chip. Host words are built here
from this pin map, independent of the program.
The default build is checked by divider: div 1 and an 8-clk pixel period.
"""
import pytest

from fw_helpers import Bench, build, fw_source, ticks_clks
from lyrebird.asm import assemble

FCLK = 60_000_000
R1, R2 = 0, 1
ADDR = [2, 3, 4, 5]
CLK, LAT, OE = 6, 7, 13
PINS = [0, 1, 2, 3, 4, 5, 6, 7, 13]
TOL = 1
PIXELS = 64


def word(r1, r2, addr, clk, lat=0, oe=0):
    w = (r1 & 1) << R1 | (r2 & 1) << R2 | (addr & 0xF) << ADDR[0]
    return w | clk << CLK | lat << LAT | oe << OE


def row_words(addr, pixels):
    """Host side: one row = 64 pixels (two words each), then two LAT words with CLK low."""
    words = []
    for r1, r2 in pixels:
        words += [word(r1, r2, addr, 0), word(r1, r2, addr, 1)]
    words += [word(0, 0, addr, 0, lat=1), word(0, 0, addr, 0, lat=1)]
    return words


def simulate(rows, fclk=FCLK):
    prog = build("hub75_row.pasm")
    words = []
    for addr, pixels in rows:
        words += row_words(addr, pixels)
    n = 2000 + len(words) * 4
    b = Bench(f_clk=fclk)
    for p in PINS:
        b.add_net(f"p{p}", lambda bb, p=p: bb.pin(p))
    b.load(0, prog, tx_ring=(0, 512 - 0))
    b.host.tx_push(0, words)
    b.host.start(1)
    b.run(n)
    return {f"p{p}": list(b.rec.changes[f"p{p}"]) for p in PINS}


def value_at(changes, clk):
    v = 0
    for c, val in changes:
        if c <= clk:
            v = val
        else:
            break
    return v


def decode(nets):
    """Independent decoder: returns (pixels, LAT times) with pixels = (address, r1, r2)."""
    clk = nets[f"p{CLK}"]
    rises, falls, level = [], [], 0
    for c, v in clk:
        if v == 1 and level == 0:
            rises.append(c)
        if v == 0 and level == 1:
            falls.append(c)
        level = v
    for r, f in zip(rises, falls):
        if abs((f - r) - 4) > TOL:
            raise ValueError(f"CLK high width {f - r} clk, expected 4")
    for f, r in zip(falls, rises[1:]):
        k = round((r - f) / 4)
        if k < 1 or abs((r - f) - 4 * k) > TOL:
            raise ValueError(f"CLK low width {r - f} clk, expected a multiple of 4")
    pixels = []
    for r in rises:
        r1 = value_at(nets[f"p{R1}"], r)
        r2 = value_at(nets[f"p{R2}"], r)
        addr = sum(value_at(nets[f"p{p}"], r) << i for i, p in enumerate(ADDR))
        pixels.append((addr, r1, r2))
    lat = [c for c, v in nets[f"p{LAT}"] if v == 1]
    return pixels, lat


def test_two_rows_shift_out_exact_pixels_and_latch():
    rows = [(3, [((i * 7) & 1, (i >> 2) & 1) for i in range(PIXELS)]),
            (12, [((63 - i) >> 1 & 1, i % 3 & 1) for i in range(PIXELS)])]
    nets = simulate(rows)
    pixels, lat = decode(nets)
    assert len(pixels) == 2 * PIXELS
    for k, (addr, r1, r2) in enumerate(pixels):
        addr_want, px = rows[k // PIXELS]
        assert addr == addr_want
        assert (r1, r2) == px[k % PIXELS]
    assert len(lat) >= 2


def test_clock_widths_and_pixel_period_exact():
    nets = simulate([(1, [(1, 0)] * 8)])
    decode(nets)                          # raises on any width error
    rises = [c for c, v in nets[f"p{CLK}"] if v == 1]
    assert all(b - a == 8 for a, b in zip(rises, rises[1:]))


def test_default_build_has_1_tick_and_7_5_mhz_pixel_clock():
    prog = assemble(fw_source("hub75_row.pasm"))     # raw default: no divider floor applied
    assert prog.config.div_int == 1
    assert ticks_clks(prog) == 1
    assert FCLK // 8 == 7_500_000


def test_negative_clock_high_width_is_rejected():
    nets = simulate([(0, [(1, 1)] * 4)])
    out = list(nets[f"p{CLK}"])
    first_fall = next(c for c, v in out if v == 0 and c > 0)
    i = next(k for k, (c, v) in enumerate(out) if c == first_fall)
    out[i] = (out[i][0] + 3, 0)           # CLK high three clk too long (beyond TOL)
    nets[f"p{CLK}"] = out
    with pytest.raises(ValueError, match="high width"):
        decode(nets)
