"""IRIG-B DC level-shift transmitter (irigb_dc.pasm), checked by an independent decoder.

Spec: IRIG Standard 200-04, format B. Text read from the standard (extracted PDF):
  * index count 10 ms; binary 0 high 0.2 (2 ms); binary 1 high 0.5 (5 ms); marker high 0.8
    (8 ms) (sections 3.2.3 and 3.2.5, 3.2.8).
  * Markers: Pr at index 0 and P0 at index 99 (one index count before Pr, section 3.2.4), P1..P9
    at 9, 19, ..., 89 (section 3.2.5). That is 11 markers and 89 data positions.
  * BCD time of year (Table 3-3): seconds units 1-4 (1,2,4,8), seconds tens 6-8
    (10,20,40); minutes units 10-13, tens 15-17; hours units 20-23, tens 25-26; days units
    30-33, tens 35-38 (10,20,40,80), hundreds 40-41 (100,200).
  * SBS (section 3.2.6): 2^0..2^8 at indices 80-88, P9 at 89, 2^9..2^16 at 90-97.
  * Not covered: year (Table 6-6; the tens weights are garbled in the extracted text) and the
    control function bits (host sends zeros).

The decoder reads the pin waveform and the literal tables above. It does not read the program,
its defines or the host packing helpers.
Scaled clock: 60 kHz, 15 clk per 0.25 ms tick, 60 clk per ms. The default 60 MHz build has a
15000-clk tick (divider), checked separately.
"""
import pytest

from fw_helpers import Bench, build

SCALE_FCLK = 60000
PIN = 14
MARKERS = {0, 9, 19, 29, 39, 49, 59, 69, 79, 89, 99}
DATA_INDICES = [i for i in range(100) if i not in MARKERS]          # 89 positions
SBS_INDICES = list(range(80, 89)) + list(range(90, 98))              # 2^0..2^16
ONE_MS_HIGH = {"0": 2, "1": 5, "M": 8}                               # high time in ms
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


def host_bits(day, hh, mm, ss):
    """Host side: the 89 data bits of one frame in index order (Table 3-3 positions)."""
    values = {
        "seconds_units": ss % 10, "seconds_tens": ss // 10 * 10,
        "minutes_units": mm % 10, "minutes_tens": mm // 10 * 10,
        "hours_units": hh % 10, "hours_tens": hh // 10 * 10,
        "days_units": day % 10, "days_tens": day // 10 % 10 * 10,
        "days_hundreds": day // 100 * 100,
    }
    bits = {i: 0 for i in range(100)}
    for name, (idx, weights) in FIELDS.items():
        n = values[name] // weights[0]
        for j, pos in enumerate(idx):
            bits[pos] = (n >> j) & 1
    sbs = hh * 3600 + mm * 60 + ss
    for j, pos in enumerate(SBS_INDICES):
        bits[pos] = (sbs >> j) & 1
    return [bits[i] for i in DATA_INDICES]


def host_words(bits):
    """MSB first, 32 bits per word, last partial word left-aligned."""
    words = []
    for i in range(0, len(bits), 32):
        chunk = bits[i:i + 32]
        v = 0
        for bit in chunk:
            v = (v << 1) | bit
        words.append(v << (32 - len(chunk)))
    return words


def simulate(frames, fclk=SCALE_FCLK):
    prog = build("irigb_dc.pasm", FCLK=fclk)
    bits = []
    for f in frames:
        bits += host_bits(*f)
    per_ms = fclk // 1000
    n = 50000 + (len(frames) + 2) * 1000 * per_ms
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


def high_runs(wave, per_ms):
    """Map rising-edge clk -> high width in ms, for each high run in the waveform."""
    runs, r = {}, None
    for x in range(len(wave)):
        if wave[x] and r is None:
            r = x
        if not wave[x] and r is not None:
            runs[r] = (x - r) / per_ms
            r = None
    return runs


def decode_frames(wave, per_ms, count):
    """Read `count` index counts from the first P0 (index 99) that is followed by Pr 10 ms later.

    Raises ValueError on a missing symbol on the 10 ms grid or a width not 2, 5 or 8 ms.
    """
    runs = high_runs(wave, per_ms)
    start = None
    for r in sorted(runs):
        if runs[r] == 8 and runs.get(r + 10 * per_ms) == 8:
            start = r + 10 * per_ms       # index 0 (Pr) of the frame after P0
            break
    if start is None:
        raise ValueError("no P0 followed by Pr (8 ms, 8 ms on the 10 ms grid)")
    out = []
    for k in range(count):
        r = start + k * 10 * per_ms
        if r not in runs:
            raise ValueError(f"no high pulse at index {k} (clk {r})")
        sym = {v: s for s, v in ONE_MS_HIGH.items()}.get(runs[r])
        if sym is None:
            raise ValueError(f"index {k} high {runs[r]} ms is not 2, 5 or 8 ms")
        out.append(sym)
    return "".join(out)


def read_time(sym):
    """Decode (day, hh, mm, ss, sbs) from one 100-index frame string; checks marker positions."""
    assert len(sym) == 100
    marks = {i for i, s in enumerate(sym) if s == "M"}
    if marks != MARKERS:
        raise ValueError(f"markers at {sorted(marks)}, expected {sorted(MARKERS)}")
    for i in DATA_INDICES:
        if sym[i] == "M":
            raise ValueError(f"data index {i} is a marker")

    def field(name):
        idx, weights = FIELDS[name]
        return sum(w for i, w in zip(idx, weights) if sym[i] == "1")

    ss = field("seconds_units") + field("seconds_tens")
    mm = field("minutes_units") + field("minutes_tens")
    hh = field("hours_units") + field("hours_tens")
    day = field("days_units") + field("days_tens") + field("days_hundreds")
    sbs = sum((1 << j) for j, i in enumerate(SBS_INDICES) if sym[i] == "1")
    if sbs != hh * 3600 + mm * 60 + ss:
        raise ValueError(f"SBS {sbs} does not match BCD time {hh}:{mm}:{ss}")
    return day, hh, mm, ss, sbs


def test_two_frames_known_time_and_sbs_with_marker_positions():
    # The first frame's Pr has no preceding P0, so the decoder syncs on the first P0-Pr pair:
    # frames sent as :56 (lost sync), :57 and :58 are decoded as :57 and :58.
    # day 358 = 24 Dec 2026; 12:34:57 = SBS 45297, 12:34:58 = SBS 45298.
    wave, per_ms = simulate([(358, 12, 34, 56), (358, 12, 34, 57), (358, 12, 34, 58)])
    syms = decode_frames(wave, per_ms, 200)
    assert read_time(syms[:100]) == (358, 12, 34, 57, 45297)
    assert read_time(syms[100:200]) == (358, 12, 34, 58, 45298)


def test_symbol_widths_and_marker_grid_are_exact():
    wave, per_ms = simulate([(1, 0, 0, 0), (1, 0, 0, 1)])
    syms = decode_frames(wave, per_ms, 100)
    assert set(syms) <= {"0", "1", "M"}
    assert {i for i, s in enumerate(syms) if s == "M"} == MARKERS


def test_default_60_mhz_build_has_quarter_ms_tick_and_divider_15000():
    prog = build("irigb_dc.pasm")
    assert prog.config.div_int == 15000


def test_negative_3ms_data_width_is_rejected():
    wave, per_ms = simulate([(358, 12, 34, 56), (358, 12, 34, 57)])
    runs = high_runs(wave, per_ms)
    start = next(r for r in sorted(runs) if runs[r] == 8 and runs.get(r + 10 * per_ms) == 8) + 10 * per_ms
    bad = list(wave)
    base = start + 10 * per_ms * 1 + 0            # index 1 of the frame (data, after Pr)
    # index 1 becomes a 3 ms high pulse (not 2, 5 or 8) whatever its bit value
    bad[base:base + 3 * per_ms] = [1] * (3 * per_ms)
    bad[base + 3 * per_ms:base + 5 * per_ms] = [0] * (2 * per_ms)
    with pytest.raises(ValueError):
        decode_frames(bad, per_ms, 10)


def test_negative_missing_marker_pulse_is_rejected():
    wave, per_ms = simulate([(358, 12, 34, 56), (358, 12, 34, 57)])
    runs = high_runs(wave, per_ms)
    start = next(r for r in sorted(runs) if runs[r] == 8 and runs.get(r + 10 * per_ms) == 8) + 10 * per_ms
    bad = list(wave)
    p9 = start + 89 * 10 * per_ms                 # P9 marker, index 89
    bad[p9:p9 + 3 * per_ms] = [0] * (3 * per_ms)   # marker high 8 ms becomes 0
    with pytest.raises(ValueError):
        decode_frames(bad, per_ms, 100)


def test_negative_symbol_one_ms_late_is_rejected():
    wave, per_ms = simulate([(358, 12, 34, 56), (358, 12, 34, 57)])
    runs = high_runs(wave, per_ms)
    start = next(r for r in sorted(runs) if runs[r] == 8 and runs.get(r + 10 * per_ms) == 8) + 10 * per_ms
    bad = list(wave)
    base = start + 2 * 10 * per_ms                # index 2: shift its high pulse 1 ms late
    bad[base:base + per_ms] = [0] * per_ms
    bad[base + per_ms:base + 2 * per_ms] = [1] * per_ms
    with pytest.raises(ValueError):
        decode_frames(bad, per_ms, 5)
