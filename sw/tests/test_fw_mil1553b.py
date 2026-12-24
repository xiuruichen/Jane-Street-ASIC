"""P13: MIL-STD-1553B bus transmitter (mil1553b_tx.pasm), checked by an independent decoder.

The decoder sees only the pin waveform (one level per clock) and the constants below. It does
not read the program, its defines, the CRC bank or the host packing helper. sigrok has no 1553
decoder, so this decoder is the oracle.

Constants (MIL-STD-1553B, 1 Mbit/s Manchester II). Section numbers are recalled from the 1978
issue and are not yet checked against a copy of the standard:
  bit = 1 us, half-bit = 0.5 us. Logic 1 = high then low; logic 0 = low then high.
  Command sync = high 1.5 us then low 1.5 us; data sync = the inverse. Sync = 3 us.
  Word = sync + 16 data bits MSB first + 1 odd-parity bit = 20 us.
  Idle between words: at least 4 us.
"""
import dataclasses

import pytest

from fw_helpers import Bench, build
from test_fw_sensors import ODD_PARITY_1BIT

HALF = 30        # 0.5 us at 60 MHz
SYNC = 90        # 1.5 us
WORD = 1200      # 20 us
GAP_MIN = 240    # 4 us
TOL = 6          # 0.1 us allowed on edge placement
PIN = 14


def simulate(words):
    """Run the firmware on (command_flag, data) words. Return the pin waveform, one level per clk."""
    prog = build("mil1553b_tx.pasm")
    prog = dataclasses.replace(prog, config=dataclasses.replace(prog.config, crc_b=ODD_PARITY_1BIT))
    n = 20000 + len(words) * (WORD + GAP_MIN + 200)   # first edge appears near clk 17830
    b = Bench()
    b.add_net("bus", lambda bb: bb.pin(PIN))
    b.load(0, prog, tx_ring=(0, 32))
    pushes = []
    for cmd, data in words:
        pushes += [1 if cmd else 0, (data & 0xFFFF) << 16]
    b.host.tx_push(0, pushes)
    b.host.start(1)
    b.run(n)
    ch = b.rec.changes["bus"]
    wave = [0] * n
    for i, (c, v) in enumerate(ch):
        nxt = ch[i + 1][0] if i + 1 < len(ch) else n
        for x in range(c, min(nxt, n)):
            wave[x] = v
    return wave


def _try(wave, r, cmd):
    """Test one sync hypothesis for a rising edge at clk r. Return a word dict, 'bad', or None."""
    if cmd:
        start, pattern = r, (1, 0)       # high 1.5 us then low 1.5 us; body starts after 3 us
    else:
        start, pattern = r - SYNC, (0, 1)  # low 1.5 us then high 1.5 us
    body = start + 2 * SYNC
    if start < 0 or body + WORD - 2 * SYNC > len(wave):
        return None
    if (wave[start + SYNC // 2], wave[start + SYNC + SYNC // 2]) != pattern:
        return None
    halves = [wave[body + k * HALF + HALF // 2] for k in range(34)]
    bits = []
    for k in range(0, 34, 2):
        a, b = halves[k], halves[k + 1]
        if a == b:
            return "bad"                  # no Manchester transition in this bit
        bits.append(1 if (a, b) == (1, 0) else 0)
    for x in range(start, body + 34 * HALF):
        if wave[x] != wave[x - 1] and x > start:
            off = (x - body) % HALF
            if min(off, HALF - off) > TOL:
                return "bad"              # edge off the half-bit grid
    data_bits, parity_bit = bits[:16], bits[16]
    value = 0
    for bit in data_bits:
        value = (value << 1) | bit
    return {"start": start, "body": body, "kind": "command" if cmd else "data",
            "data": value, "parity_ok": (sum(data_bits) + parity_bit) % 2 == 1,
            "end": body + 34 * HALF}


def decode(wave):
    """Find every word. Raise ValueError on any coding or timing violation."""
    words, last_end = [], -1
    for r in range(1, len(wave)):
        if wave[r] != 1 or wave[r - 1] != 0 or r <= last_end:
            continue
        results = [_try(wave, r, cmd) for cmd in (True, False)]
        found = [w for w in results if isinstance(w, dict)]
        if len(found) > 1:
            raise ValueError(f"ambiguous sync at clk {r}")
        if found:
            words.append(found[0])
            last_end = found[0]["end"]
        elif "bad" in results:
            raise ValueError(f"1553 coding or timing violation near clk {r}")
    return words


def _first_sync_rise(wave):
    return next(x for x in range(1, len(wave)) if wave[x] == 1 and wave[x - 1] == 0)


def test_words_decode_with_spec_sync_manchester_and_parity():
    wave = simulate([(True, 0xA5C3), (False, 0x1234), (True, 0x0000)])
    got = decode(wave)
    assert [w["kind"] for w in got] == ["command", "data", "command"]
    assert [w["data"] for w in got] == [0xA5C3, 0x1234, 0x0000]
    assert all(w["parity_ok"] for w in got)


def test_odd_parity_values():
    # 0x0000 has no ones -> parity bit 1; 0xFFFF has sixteen ones -> parity bit 0;
    # 0x0001 has one one -> parity bit 0. Every word must have an odd total.
    wave = simulate([(True, 0x0000), (False, 0xFFFF), (True, 0x0001)])
    got = decode(wave)
    assert [w["data"] for w in got] == [0x0000, 0xFFFF, 0x0001]
    assert [w["parity_ok"] for w in got] == [True, True, True]


def test_timing_half_bit_30_clk_sync_1p5_us_word_20_us_gap_4_us():
    wave = simulate([(True, 0xA5C3), (False, 0x0F0F)])
    got = decode(wave)
    assert len(got) == 2
    w0, w1 = got
    # sync halves are exactly 1.5 us each
    assert sum(wave[w0["start"]:w0["start"] + SYNC]) == SYNC
    assert sum(wave[w0["start"] + SYNC:w0["start"] + 2 * SYNC]) == 0
    assert sum(wave[w1["start"]:w1["start"] + SYNC]) == 0
    assert sum(wave[w1["start"] + SYNC:w1["start"] + 2 * SYNC]) == SYNC
    # word is 3 us sync + 17 us of data and parity = 20 us
    assert w0["end"] - w0["start"] == WORD
    # next word's sync starts at least 4 us after this word ends
    assert w1["start"] - w0["end"] >= GAP_MIN, w1["start"] - w0["end"]
    # every data half-bit boundary is an exact 30 clk step (60 MHz build)
    edges = [x for x in range(w0["body"], w0["end"]) if wave[x] != wave[x - 1]]
    assert edges and all((x - w0["body"]) % HALF == 0 for x in edges)


def test_negative_edge_moved_0p2_us_is_rejected():
    wave = simulate([(True, 0xA5C3)])
    assert decode(wave)[0]["data"] == 0xA5C3
    r = _first_sync_rise(wave)
    body = r + 2 * SYNC
    e = next(x for x in range(body + 1, body + 34 * HALF) if wave[x] != wave[x - 1])
    bad = list(wave)
    bad[e:e + 12] = [wave[e - 1]] * 12          # this edge comes 0.2 us late
    with pytest.raises(ValueError):
        decode(bad)


def test_negative_missing_transition_is_rejected():
    wave = simulate([(False, 0xA5C3)])
    r = _first_sync_rise(wave)
    body = r + SYNC
    k = 3                                        # half-bit 3 joins half-bit 2: no transition
    lvl = wave[body + (k - 1) * HALF + HALF // 2]
    bad = list(wave)
    for x in range(body + k * HALF, body + (k + 1) * HALF):
        bad[x] = lvl
    with pytest.raises(ValueError):
        decode(bad)


def test_negative_swapped_bit_fails_parity():
    wave = simulate([(True, 0x8001)])
    r = _first_sync_rise(wave)
    body = r + 2 * SYNC
    k = 2 * 5                                    # data bit 5: swap its two halves
    h0, h1 = body + k * HALF, body + (k + 1) * HALF
    bad = list(wave)
    bad[h0:h1] = [wave[h1 + 1]] * HALF
    bad[h1:h1 + HALF] = [wave[h0 + 1]] * HALF
    got = decode(bad)
    assert got and got[0]["parity_ok"] is False
