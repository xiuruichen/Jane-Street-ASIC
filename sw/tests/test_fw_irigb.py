"""IRIG-B DC level-shift transmitter (irigb_dc.pasm), checked by an independent symbol decoder.

Spec (IRIG Standard 200-04, format B000, read from the standard text):
  * 100 index counts per 1 s frame, 10 ms each (Table 3-3 section, "100 pps 10 milliseconds").
  * binary 0 high 0.2 of an index count (2 ms); binary 1 high 0.5 (5 ms); position identifier
    high 0.8 (8 ms) (section 3.2.4 / 3.2.5 / 3.2.8).
  * position identifiers P0 (index 0, the frame reference Pr), P1..P9 at indices 9, 19, 29, 39,
    49, 59, 69, 79, 89 (section 3.2.5, every tenth bit).
  * BCD time of year, Table 3-3 and Table 6-5: seconds units 1-4 (1,2,4,8), seconds tens
    6-8 (10,20,40); minutes units 10-13, tens 15-17; hours units 20-23, tens 25-26; days
    units 30-33, tens 35-38 (10,20,40,80), hundreds 40-41 (100,200).
The year field (Table 6-6) and control/SBS bits are not checked here: the extraction of Table
6-6 is garbled for the year tens weights. The host sends them as zero.

The decoder below reads only the pin waveform and the literal table above. It does not read the
program, its defines or the host's bit packing.
Scaled clock: 60 kHz, 15 clk per 0.25 ms tick, 60 clk per ms. The default 60 MHz build has a
15000-clk tick (divider) and is checked separately.
"""
import dataclasses

import pytest

from fw_helpers import Bench, build

SCALE_FCLK = 60000            # 15 clk per 0.25 ms tick, 60 clk per ms, in the test build
MS = 60                       # clks per millisecond at the scaled clock
PIN = 14
SYMBOL_MS = 10
HIGH_MS = {"0": 2, "1": 5, "P": 8}
P_INDICES = {0, 9, 19, 29, 39, 49, 59, 69, 79, 89}
DATA_INDICES = [i for i in range(100) if i not in P_INDICES]

# (field, index, weight) for the BCD time of year, from Table 3-3 / Table 6-5. Weights in order.
FIELDS = {
    "seconds_units": ([1, 2, 3, 4], [1, 2, 4, 8]),
    "seconds_tens": ([6, 7, 8], [10, 20, 40]),
    "minutes_units": ([10, 11, 12, 13], [1, 2, 4, 8]),
    "minutes_tens": ([15, 16, 17], [10, 20, 40]),
    "hours_units": ([20, 21, 22, 23], [1, 2, 4, 8]),
    "hours_tens": ([25, 26], [10, 20]),
    "days_units": ([30, 31, 32, 33], [1, 2, 4, 8]),
    "days_tens": ([35, 36, 37, 38], [10, 20, 40, 80]),
    "days_hundreds": ([40, 41], [100, 200]),
}


def encode_field(value, weights):
    """Return {index: bit} for one BCD field. weights[0] is the field unit."""
    w0 = weights[0]
    assert value % w0 == 0 and value // w0 < 2 ** len(weights), (value, weights)
    n = value // w0
    return [(1 if (n >> i) & 1 else 0) for i in range(len(weights))]


def frame_data_bits(day, hh, mm, ss):
    """Host side: the 90 data bits of one frame (index order), from a time of year."""
    values = {
        "seconds_units": ss % 10, "seconds_tens": ss // 10 * 10,
        "minutes_units": mm % 10, "minutes_tens": mm // 10 * 10,
        "hours_units": hh % 10, "hours_tens": hh // 10 * 10,
        "days_units": day % 10, "days_tens": (day // 10 % 10) * 10,
        "days_hundreds": day // 100 * 100,
    }
    bits = {i: 0 for i in range(100)}
    for name, (idx, weights) in FIELDS.items():
        for i, b in zip(idx, encode_field(values[name], weights)):
            bits[i] = b
    return [bits[i] for i in DATA_INDICES]


def host_words(bits):
    """Host packing: MSB first, 32 bits per word; the last partial word is left-aligned."""
    words = []
    for i in range(0, len(bits), 32):
        chunk = bits[i:i + 32]
        v = 0
        for bit in chunk:
            v = (v << 1) | bit
        words.append(v << (32 - len(chunk)))
    return words


def simulate(frames, fclk=SCALE_FCLK):
    """frames: list of (day, hh, mm, ss). Runs the chip and returns the pin waveform."""
    prog = build("irigb_dc.pasm", FCLK=fclk)
    bits = []
    for f in frames:
        bits += frame_data_bits(*f)
    per_ms = fclk // 1000
    n = 30000 + len(frames) * 1000 * per_ms + 4000
    b = Bench(f_clk=fclk)
    b.add_net("bus", lambda bb: bb.pin(PIN))
    b.load(0, prog, tx_ring=(0, 64))
    b.host.tx_push(0, host_words(bits))
    b.host.start(1)
    b.run(n)
    ch = b.rec.changes["bus"]
    wave = [0] * n
    for i, (c, v) in enumerate(ch):
        nxt = ch[i + 1][0] if i + 1 < len(ch) else n
        for x in range(c, min(nxt, n)):
            wave[x] = v
    return wave, per_ms


def decode_symbols(wave, per_ms, count):
    """Read `count` symbols on the 10 ms grid starting at the first 8 ms high (frame start).

    Raises ValueError on a missing edge, a high width that is not 2, 5 or 8 ms, or a symbol
    not on the 10 ms grid. Returns a string of '0', '1' and 'P'.
    """
    rises = [x for x in range(1, len(wave)) if wave[x] == 1 and wave[x - 1] == 0]
    start = None
    for r in rises:
        run = next((x for x in range(r, len(wave)) if wave[x] == 0), None)
        if run is not None and (run - r) == HIGH_MS["P"] * per_ms:
            start = r
            break
    if start is None:
        raise ValueError("no 8 ms position identifier found")
    out = []
    for k in range(count):
        r = start + k * SYMBOL_MS * per_ms
        if r + SYMBOL_MS * per_ms > len(wave):
            break
        if wave[r] != 1 or wave[r - 1] != 0:
            raise ValueError(f"no rising edge on the 10 ms grid for symbol {k} at clk {r}")
        fall = next((x for x in range(r, r + SYMBOL_MS * per_ms) if wave[x] == 0), None)
        if fall is None:
            raise ValueError(f"symbol {k} high for a full 10 ms")
        width = fall - r
        sym = {v * per_ms: s for s, v in HIGH_MS.items()}.get(width)
        if sym is None:
            raise ValueError(f"symbol {k} high {width / per_ms} ms is not 2, 5 or 8 ms")
        out.append(sym)
    return "".join(out)


def read_time(frame):
    """Decode day, hh, mm, ss from one 100-symbol frame, checking the position identifiers."""
    assert len(frame) == 100
    marks = {i for i, s in enumerate(frame) if s == "P"}
    if marks != P_INDICES:
        raise ValueError(f"position identifiers at {sorted(marks)}, expected {sorted(P_INDICES)}")

    def field(name):
        idx, weights = FIELDS[name]
        return sum(w for i, w in zip(idx, weights) if frame[i] == "1")

    ss = field("seconds_units") + field("seconds_tens")
    mm = field("minutes_units") + field("minutes_tens")
    hh = field("hours_units") + field("hours_tens")
    day = field("days_units") + field("days_tens") + field("days_hundreds")
    return day, hh, mm, ss


def test_two_frames_decode_to_known_time_of_day_with_marker_positions():
    # day 358 = 24 Dec 2026 (non-leap year), 12:34:56, then the next second
    wave, per_ms = simulate([(358, 12, 34, 56), (358, 12, 34, 57)])
    syms = decode_symbols(wave, per_ms, 200)
    assert len(syms) == 200
    assert read_time(syms[:100]) == (358, 12, 34, 56)
    assert read_time(syms[100:200]) == (358, 12, 34, 57)


def test_symbol_widths_and_10_ms_grid_are_exact():
    wave, per_ms = simulate([(1, 0, 0, 0)])
    syms = decode_symbols(wave, per_ms, 100)
    assert syms[0] == "P" and set(syms) <= {"0", "1", "P"}
    assert [i for i, s in enumerate(syms) if s == "P"] == sorted(P_INDICES)


def test_default_60_mhz_build_has_quarter_ms_tick_and_divider_15000():
    prog = build("irigb_dc.pasm")
    assert prog.config.div_int == 15000


def test_negative_width_3ms_is_rejected():
    wave, per_ms = simulate([(358, 12, 34, 56)])
    r = next(x for x in range(1, len(wave)) if wave[x] == 1 and wave[x - 1] == 0)
    bad = list(wave)
    # symbol 1 (a data symbol) gets 0.5 ms extra high time
    base = r + SYMBOL_MS * per_ms
    fall = next(x for x in range(base, base + SYMBOL_MS * per_ms) if bad[x] == 0)
    bad[fall:fall + per_ms // 2] = [1] * (per_ms // 2)
    with pytest.raises(ValueError):
        decode_symbols(bad, per_ms, 10)


def test_negative_missing_position_identifier_is_rejected():
    wave, per_ms = simulate([(358, 12, 34, 56)])
    syms = decode_symbols(wave, per_ms, 100)
    assert read_time(syms) == (358, 12, 34, 56)
    # a position identifier shortened to 2 ms: the decoder must reject the frame
    p9 = syms.index("P", 1)
    shortened = syms[:p9] + "0" + syms[p9 + 1:]
    with pytest.raises(ValueError):
        read_time(shortened)


def test_negative_symbol_one_ms_late_is_rejected():
    wave, per_ms = simulate([(358, 12, 34, 56)])
    r = next(x for x in range(1, len(wave)) if wave[x] == 1 and wave[x - 1] == 0)
    bad = list(wave)
    # symbol 2 is high 1 ms later than the grid: its rising edge is off the 10 ms grid
    base = r + 2 * SYMBOL_MS * per_ms
    bad[base:base + per_ms] = [0] * per_ms
    with pytest.raises(ValueError):
        decode_symbols(bad, per_ms, 5)
