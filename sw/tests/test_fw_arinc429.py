"""ARINC 429 transmitter (arinc429_tx.pasm), checked by an independent BPRZ decoder.

The decoder reads only the two pin waveforms (Data A on P14, Data B on P15, one level per clk)
and the constants below. It does not read the program, the defines or the host packing helper.
sigrok has no ARINC 429 decoder.

Constants (ARINC 429, high speed 100 kbit/s; cited from memory of ARINC Specification 429 /
Mark 33 and checked against the Wikipedia summary, which gives 100 kbit/s and 32-bit words but
no bit timing). UNVERIFIED against the primary text, which is paywalled:
  bit = 10 us; a 1 is a positive pulse (A high, B low) for 5 us then null for 5 us;
  a 0 is a negative pulse (A low, B high) for 5 us then null; null is both low.
  Word = 32 bits, bit 1 first. Gap of at least 4 bit times between words.
  Layout (wire bit numbers 1..32): label 1-8, SDI 9-10, data 11-29, SSM 30-31, parity 32 (odd).
"""
import dataclasses

import pytest

from fw_helpers import Bench, build

CLK_PER_US = 60
BIT = 600          # 10 us
PULSE = 300        # 5 us
GAP_MIN = 2400     # 4 bit times
PIN_A, PIN_B = 14, 15
WORD_BITS = 32


def wire_word(label8, sdi, data19, ssm):
    """Build wire bits 1..32 from the field values (label8 sent as bits 1..8 in the order given)."""
    bits = [(label8 >> (7 - i)) & 1 for i in range(8)]          # bit 1 is the MSB of label8
    bits += [(sdi >> (1 - i)) & 1 for i in range(2)]           # SDI bits 9-10
    bits += [(data19 >> (18 - i)) & 1 for i in range(19)]      # data bits 11-29, MSB first
    bits += [(ssm >> (1 - i)) & 1 for i in range(2)]           # SSM bits 30-31
    if sum(bits) % 2 == 0:                                     # odd parity over bits 1-31 -> bit 32
        bits.append(1)
    else:
        bits.append(0)
    assert len(bits) == WORD_BITS
    return bits


def host_pushes(bits_list):
    """Host packing: each wire bit b becomes the pair (1-b, b); 16 pairs per 32-bit push."""
    pushes = []
    for bits in bits_list:
        pairs = []
        for b in bits:
            pairs += [1 - b, b]
        for i in range(0, len(pairs), 32):
            v = 0
            for bit in pairs[i:i + 32]:
                v = (v << 1) | bit
            pushes.append(v)
    return pushes


def simulate(bits_list):
    prog = build("arinc429_tx.pasm")
    words = len(bits_list)
    n = 32000 + words * 72 * 300 + 4000   # first word starts near clk 29860
    b = Bench()
    b.add_net("A", lambda bb: bb.pin(PIN_A))
    b.add_net("B", lambda bb: bb.pin(PIN_B))
    b.load(0, prog, tx_ring=(0, 32))
    b.host.tx_push(0, host_pushes(bits_list))
    b.host.start(1)
    b.run(n)
    out = {}
    for name in ("A", "B"):
        ch = b.rec.changes[name]
        wave = [0] * n
        for i, (c, v) in enumerate(ch):
            nxt = ch[i + 1][0] if i + 1 < len(ch) else n
            for x in range(c, min(nxt, n)):
                wave[x] = v
        out[name] = wave
    return out["A"], out["B"]


def decode(wa, wb):
    """Find words from the pin waveforms. Raise ValueError on a bad symbol or width."""
    words, t = [], 0
    n = len(wa)
    while t + BIT * WORD_BITS <= n:
        # a word starts at the first non-null symbol
        if (wa[t], wb[t]) == (0, 0):
            t += 1
            continue
        bits = []
        for i in range(WORD_BITS):
            s = t + i * BIT
            pa = wa[s:s + PULSE]
            pb = wb[s:s + PULSE]
            na = wa[s + PULSE:s + BIT]
            nb = wb[s + PULSE:s + BIT]
            if len(set(pa)) != 1 or len(set(pb)) != 1 or set(na) != {0} or set(nb) != {0}:
                raise ValueError(f"bit {i + 1}: pulse or null not held for 5 us")
            pair = (pa[0], pb[0])
            if pair == (1, 0):
                bits.append(1)
            elif pair == (0, 1):
                bits.append(0)
            else:
                raise ValueError(f"bit {i + 1}: invalid pair {pair}")
        # the next symbol after the word must start at least 4 bit times after the last null
        end = t + WORD_BITS * BIT
        nxt = end
        while nxt < n and (wa[nxt], wb[nxt]) == (0, 0):
            nxt += 1
        gap = nxt - end
        if nxt < n and gap < GAP_MIN:
            raise ValueError(f"gap {gap} clk is less than 4 bit times")
        words.append({"start": t, "bits": bits, "gap": gap,
                      "parity_ok": sum(bits) % 2 == 1})
        t = nxt if nxt < n else n
    return words


def _word_start(wa, wb):
    return next(x for x in range(len(wa)) if wa[x] or wb[x])


def fields(bits):
    label = sum(bits[i] << (7 - i) for i in range(8))
    sdi = bits[8] * 2 + bits[9]
    data = 0
    for i in range(19):
        data = (data << 1) | bits[10 + i]
    ssm = bits[29] * 2 + bits[30]
    return label, sdi, data, ssm


def test_word_round_trips_through_pins_with_fields_and_odd_parity():
    w1 = wire_word(0xC2, 0b10, 0x2A5C3, 0b11)
    w2 = wire_word(0x03, 0b01, 0x00001, 0b00)
    got = decode(*simulate([w1, w2]))
    assert [g["bits"] for g in got] == [w1, w2]
    assert all(g["parity_ok"] for g in got)
    assert fields(got[0]["bits"]) == (0xC2, 0b10, 0x2A5C3, 0b11)
    assert fields(got[1]["bits"]) == (0x03, 0b01, 0x00001, 0b00)


def test_timing_is_10_us_bits_5_us_pulses_and_4_bit_gap():
    w = wire_word(0x55, 0, 0x7FFFF, 0)
    got = decode(*simulate([w, w]))
    assert len(got) == 2
    assert got[0]["bits"] == w
    # 5 us pulses and nulls: the decoder already requires them, and the gap is at least 40 us
    assert got[0]["gap"] >= GAP_MIN, got[0]["gap"]


def test_negative_pulse_width_error_is_rejected():
    w = wire_word(0x11, 0, 0x12345, 0)
    wa, wb = simulate([w])
    decode(wa, wb)
    # bit 7: the pulse runs 30 clk into the null slot
    s = _word_start(wa, wb) + 6 * BIT
    bad_a = list(wa)
    bad_a[s + PULSE:s + PULSE + 30] = [1] * 30   # the pulse runs 0.5 us into the null
    with pytest.raises(ValueError):
        decode(bad_a, wb)


def test_negative_invalid_symbol_is_rejected():
    w = wire_word(0x0F, 0, 0x00FF0, 0)
    wa, wb = simulate([w])
    s = _word_start(wa, wb) + 3 * BIT
    bad_a, bad_b = list(wa), list(wb)
    for x in range(s, s + PULSE):           # bit 4: both lines high is not a valid symbol
        bad_a[x] = 1
        bad_b[x] = 1
    with pytest.raises(ValueError):
        decode(bad_a, bad_b)


def test_negative_flipped_bit_fails_parity():
    w = wire_word(0xAA, 0, 0x0F0F0, 0)
    wa, wb = simulate([w])
    s = _word_start(wa, wb) + 12 * BIT      # bit 13: swap A and B for its pulse
    bad_a, bad_b = list(wa), list(wb)
    for x in range(s, s + PULSE):
        bad_a[x], bad_b[x] = wb[x], wa[x]
    got = decode(bad_a, bad_b)
    assert got and got[0]["parity_ok"] is False
