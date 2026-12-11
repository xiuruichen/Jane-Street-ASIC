"""P10: SPI-like display and audio links (I2S, APA102, MAX7219), sigrok decoders.
Output-only programs, 60 MHz real time (frames are short)."""
import pytest

from fw_helpers import Bench, build
from fw_models import first_change, sigrok_run
from polyglot.trace import have_sigrok, scaled_rate

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")


def run_prog(src, words, clks, nets, ring=64, **defs):
    prog = build(src, **defs)
    b = Bench()
    for name, fn in nets.items():
        b.add_net(name, fn)
    b.load(0, prog, tx_ring=(0, ring))
    b.host.tx_push(0, words)
    b.host.start(1)
    b.run(clks)
    return b, prog


# ---- I2S ------------------------------------------------------------------------------
def run_i2s(samples):
    words = [l << 16 | r for l, r in samples]
    return run_prog("i2s_tx.pasm", words, len(samples) * 66 * 20 + 3000,
                    {"bclk": lambda b: b.pin(0), "ws": lambda b: b.pin(1), "sd": lambda b: b.pin(2)})


SAMPLES = [(0x1234, 0xABCD), (0x0001, 0x8000), (0xFFFF, 0x0000), (0x5A5A, 0xA5A5)]


@needs_sigrok
def test_i2s_sigrok(tmp_path):
    b, prog = run_i2s(SAMPLES)
    start = first_change(b.rec, "bclk", 1) - 200
    out = sigrok_run(tmp_path, b, ["bclk", "ws", "sd"], "i2s:sck=bclk:ws=ws:sd=sd", "i2s=left:i2s=right",
                     start=start, real=True)
    vals = [int(t.split(": ")[1], 16) for d, t in out]
    exp = [x for l, r in SAMPLES for x in (l, r)]
    # the decoder annotates a channel when WS changes, so the final right channel stays open
    assert vals == exp[:-1], (vals, exp)
    assert [t.split(":")[0] for d, t in out] == ["Left channel", "Right channel"] * 3 + ["Left channel"]


# ---- APA102 ---------------------------------------------------------------------------
def apa_word(bri, r, g, b_):
    return bri << 24 | b_ << 16 | g << 8 | r


def run_apa(leds):
    words = [len(leds)] + [apa_word(*x) for x in leds]
    return run_prog("apa102_tx.pasm", words, (len(leds) * 40 + 200) * 12 + 3000,
                    {"sck": lambda b: b.pin(0), "mosi": lambda b: b.pin(1)})


def spi_bits_mode0(b):
    """Reference: MOSI sampled on every rising SCK edge (SPI mode 0), as bits."""
    return [b.rec.level_at("mosi", c - 1) for c, v in b.rec.changes["sck"] if v == 1 and c > 3000]


LEDS = [(31, 255, 0, 0), (5, 0, 255, 0), (1, 1, 2, 3)]


def test_apa102_bitstream_matches_spec():
    b, prog = run_apa(LEDS)
    bits = spi_bits_mode0(b)
    exp = [0] * 32
    for bri, r, g, bl in LEDS:
        w = 0xE0 << 24 | bri << 24 | bl << 16 | g << 8 | r
        exp += [(w >> (31 - i)) & 1 for i in range(32)]
    exp += [1] * 64
    assert bits == exp


@needs_sigrok
def test_apa102_sigrok_spi_bytes(tmp_path):
    """rgb_led_spi decodes WS2801 (3-byte pixels), not APA102, so the byte stream is
    checked with the spi decoder against the APA102 frame layout."""
    b, prog = run_apa(LEDS)
    start = first_change(b.rec, "sck", 1) - 100
    out = sigrok_run(tmp_path, b, ["sck", "mosi"], "spi:clk=sck:mosi=mosi:cpol=0:cpha=0:wordsize=8",
                     "spi=mosi-data", start=start)
    got = [int(t, 16) for d, t in out]
    exp = [0] * 4
    for bri, r, g, bl in LEDS:
        exp += [0xE0 | bri, bl, g, r]
    exp += [0xFF] * 8
    assert got == exp


# ---- MAX7219 --------------------------------------------------------------------------
def run_max(words):
    return run_prog("max7219_display.pasm", words, (len(words) + 5) * 30 * 12 + 3000,
                    {"clk": lambda b: b.pin(0), "din": lambda b: b.pin(1), "load": lambda b: b.pin(2)})


def max_frames(b):
    """Reference: 16-bit frames latched on the rising LOAD edge, clocked on rising CLK."""
    frames, bits = [], []
    ev = sorted([(c, "clk", v) for c, v in b.rec.changes["clk"]] + [(c, "load", v) for c, v in b.rec.changes["load"]])
    for c, n, v in ev:
        if c < 3000:
            continue
        if n == "clk" and v == 1:
            bits.append(b.rec.level_at("din", c - 1))
        if n == "load" and v == 1 and len(bits) >= 16:
            frames.append(int("".join(map(str, bits[-16:])), 2))
            bits = []
    return frames


DIGITS = [0x0100 | 5, 0x0200 | 0x7F, 0x0800 | 0x01]
INIT = [0x0C01, 0x0900, 0x0B07, 0x0A08, 0x0F00]


def test_max7219_init_and_digits():
    b, prog = run_max(DIGITS)
    assert max_frames(b) == INIT + DIGITS


@needs_sigrok
def test_max7219_sigrok(tmp_path):
    b, prog = run_max(DIGITS)
    start = first_change(b.rec, "load", 0) - 100
    out = sigrok_run(tmp_path, b, ["clk", "din", "load"], "spi:clk=clk:mosi=din:cs=load:cpol=0:cpha=0:wordsize=8,max7219",
                     "max7219", start=start)
    txt = [t for d, t in out]
    assert txt == ["Shutdown: off", "Decode: 0b00000000", "Scan limit: 8", "Intensity: 8",
                   "Display test: off", "Digit 1: 05", "Digit 2: 7F", "Digit 8: 01"], txt
