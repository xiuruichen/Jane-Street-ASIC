"""IRIG-B DC level-shift transmitter (irigb_dc.pasm), checked by an independent symbol decoder.

The decoder reads only the pin waveform and the symbol widths below. It does not read the
program, its defines or the host's symbol expansion. sigrok has no IRIG-B decoder.

Symbol widths (IRIG 200 DC level shift, from the Wikipedia summary; UNVERIFIED against the
standard text): period 10 ms; logic 0 high 2 ms; logic 1 high 5 ms; position identifier high 8 ms.
The test runs at a scaled clock (60 kHz, 60 clk per ms) so one second is 60000 clks; the
default 60 MHz build is checked separately for its 60000-clk tick (div).
"""
import dataclasses

import pytest

from fw_helpers import Bench, build

SCALE_FCLK = 60000            # 60 clk per 1 ms tick in the test build
MS = 60                       # clks per millisecond at the scaled clock
PIN = 14
SYMBOL_MS = 10
HIGH_MS = {"0": 2, "1": 5, "P": 8}


def symbols_to_ticks(symbols):
    """Host-side expansion: 10 tick bits per symbol, high for the symbol's high time."""
    ticks = []
    for s in symbols:
        h = HIGH_MS[s]
        ticks += [1] * h + [0] * (SYMBOL_MS - h)
    return ticks


def host_words(ticks):
    """Host packing: one bit per tick, MSB first; the last partial word is left-aligned."""
    words = []
    for i in range(0, len(ticks), 32):
        chunk = ticks[i:i + 32]
        v = 0
        for bit in chunk:
            v = (v << 1) | bit
        words.append(v << (32 - len(chunk)))
    return words


def simulate(symbols, fclk=SCALE_FCLK):
    prog = build("irigb_dc.pasm", FCLK=fclk)
    ticks = symbols_to_ticks(symbols)
    n = 30000 + len(ticks) * (fclk // 1000) + 2000   # start latency is about 17.8k clk
    b = Bench(f_clk=fclk)
    b.add_net("bus", lambda bb: bb.pin(PIN))
    b.load(0, prog, tx_ring=(0, 64))
    b.host.tx_push(0, host_words(ticks))
    b.host.start(1)
    b.run(n)
    ch = b.rec.changes["bus"]
    per_ms = fclk // 1000
    wave = [0] * n
    for i, (c, v) in enumerate(ch):
        nxt = ch[i + 1][0] if i + 1 < len(ch) else n
        for x in range(c, min(nxt, n)):
            wave[x] = v
    return wave, per_ms


def decode(wave, per_ms):
    """Read symbols from rising edges. Raise ValueError on a bad width or period."""
    rises = [x for x in range(1, len(wave)) if wave[x] == 1 and wave[x - 1] == 0]
    out = []
    for i, r in enumerate(rises):
        if i + 1 < len(rises) and rises[i + 1] - r != SYMBOL_MS * per_ms:
            # a symbol period must be exactly 10 ms; the last rise may be cut off by the run
            raise ValueError(f"symbol period {(rises[i + 1] - r) / per_ms} ms at clk {r}")
        fall = next((x for x in range(r, len(wave)) if wave[x] == 0), None)
        if fall is None:
            break
        width = (fall - r) / per_ms
        sym = {2: "0", 5: "1", 8: "P"}.get(int(width) if width == int(width) else -1)
        if sym is None:
            raise ValueError(f"high width {width} ms at clk {r} is not 2, 5 or 8 ms")
        out.append(sym)
    return out


def test_symbols_decode_with_spec_widths_and_period():
    syms = ["P", "0", "1", "1", "0", "P", "1", "0", "0", "1", "P"]
    wave, per_ms = simulate(syms)
    got = decode(wave, per_ms)
    assert got[:len(syms)] == syms


def test_default_60_mhz_build_has_1_ms_tick_and_divider_60000():
    prog = build("irigb_dc.pasm")
    assert prog.config.div_int == 60000


def test_negative_width_error_is_rejected():
    syms = ["0", "1", "0", "P"]
    wave, per_ms = simulate(syms)
    assert decode(wave, per_ms)[:4] == syms
    r = next(x for x in range(1, len(wave)) if wave[x] == 1 and wave[x - 1] == 0)
    bad = list(wave)
    # the first symbol's high time becomes 3 ms instead of 2 ms: decoder must reject
    bad[r + 2 * per_ms:r + 3 * per_ms] = [1] * per_ms
    with pytest.raises(ValueError):
        decode(bad, per_ms)


def test_negative_period_error_is_rejected():
    syms = ["0", "0", "1"]
    wave, per_ms = simulate(syms)
    rises = [x for x in range(1, len(wave)) if wave[x] == 1 and wave[x - 1] == 0]
    bad = list(wave)
    # the second symbol starts 1 ms late: the period from symbol 1 to symbol 2 is 11 ms
    r = rises[1]
    bad[r:r + per_ms] = [0] * per_ms
    bad[r + per_ms:r + per_ms + 2 * per_ms] = [1] * (2 * per_ms)
    with pytest.raises(ValueError):
        decode(bad, per_ms)
