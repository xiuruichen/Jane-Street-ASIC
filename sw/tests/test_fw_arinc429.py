"""ARINC 429 transmitter (arinc429_tx.pasm), checked by an independent BPRZ decoder.

The decoder reads only the two pin waveforms (Data A on P14, Data B on P15, one level per clk)
and the constants below. It does not read the program, its defines or the word packing helper.
sigrok has no ARINC 429 decoder.

Constants (ARINC 429 high speed, 100 kbit/s, as recalled from ARINC Specification 429; the
primary text is paywalled and was not read):
  bit = 10 us. A 1 is A high / B low for 5 us then null; a 0 is A low / B high for 5 us then
  null; null is both low. Word = 32 bits, wire bit 1 first. Gap of at least 4 bit times.
  Layout (wire bits 1-32): label 1-8 (MSB first), SDI 9-10, data 11-29 (LSB first),
  SSM 30-31, parity 32 (odd over all 32 bits).

Anchor: the Rust arinc429 crate test vector 0xE01F4050 (label octal 012 ground speed,
data 2000, SSM 3, SDI 0, odd parity). The crate writes wire bit k at integer bit k-1 with the
label bit-reversed. Anchor source: https://docs.rs/arinc429 (third party, not the standard).
"""
import dataclasses

import pytest

from fw_helpers import Bench, build

BIT = 600           # 10 us at 60 MHz
PULSE = 300         # 5 us
WORD = 32 * BIT
PERIOD = WORD + 2400   # word + 4 bit times
PIN_A, PIN_B = 14, 15
ANCHOR = 0xE01F4050


def wire_bits(word32):
    """Wire bit k (1..32) is integer bit k-1 of the word."""
    return [(word32 >> k) & 1 for k in range(32)]


def odd_word(value):
    """Set bit 31 so that the 32-bit word has an odd number of ones."""
    v = value & 0x7FFFFFFF
    return v | (0 if bin(v).count("1") % 2 == 1 else 1 << 31)


def simulate(words):
    prog = build("arinc429_tx.pasm")
    n = 32000 + len(words) * PERIOD + 4000   # first word starts near clk 29860
    b = Bench()
    b.add_net("A", lambda bb: bb.pin(PIN_A))
    b.add_net("B", lambda bb: bb.pin(PIN_B))
    b.load(0, prog, tx_ring=(0, 32))
    b.host.tx_push(0, list(words))
    b.host.start(1)
    b.run(n)
    waves = {}
    for name in ("A", "B"):
        ch = b.rec.changes[name]
        wave = [0] * n
        for i, (c, v) in enumerate(ch):
            nxt = ch[i + 1][0] if i + 1 < len(ch) else n
            for x in range(c, min(nxt, n)):
                wave[x] = v
        waves[name] = wave
    return waves["A"], waves["B"]


def decode(wa, wb):
    """Find words from the pin waveforms. Raise ValueError on a bad symbol or width."""
    words, t, n = [], 0, len(wa)
    while t < n:
        if (wa[t], wb[t]) == (0, 0):
            t += 1
            continue
        if t + WORD > n:
            break
        bits = []
        for i in range(32):
            s = t + i * BIT
            pa, pb = wa[s:s + PULSE], wb[s:s + PULSE]
            na, nb = wa[s + PULSE:s + BIT], wb[s + PULSE:s + BIT]
            if len(set(pa)) != 1 or len(set(pb)) != 1 or any(na) or any(nb):
                raise ValueError(f"bit {i + 1}: pulse or null not held for 5 us")
            pair = (pa[0], pb[0])
            if pair == (1, 0):
                bits.append(1)
            elif pair == (0, 1):
                bits.append(0)
            else:
                raise ValueError(f"bit {i + 1}: invalid pair {pair}")
        words.append({"start": t, "bits": bits, "parity_ok": sum(bits) % 2 == 1})
        t += WORD
        while t < n and (wa[t], wb[t]) == (0, 0):
            t += 1
    return words


def as_word(bits):
    return sum(b << k for k, b in enumerate(bits))


def fields(bits):
    """Decode a wire-bit list with the spec layout (label MSB first, data LSB first)."""
    label = sum(bits[k] << (7 - k) for k in range(8))          # wire bit 1 is label MSB
    sdi = bits[8] + 2 * bits[9]
    data = sum(bits[10 + j] << j for j in range(19))            # wire bit 11 is data LSB
    ssm = bits[29] + 2 * bits[30]
    return label, sdi, data, ssm


def test_published_word_e01f4050_decodes_to_ground_speed():
    wa, wb = simulate([ANCHOR])
    got = decode(wa, wb)
    assert len(got) == 1
    assert got[0]["bits"] == wire_bits(ANCHOR)
    label, sdi, data, ssm = fields(got[0]["bits"])
    assert (label, sdi, data, ssm) == (0o12, 0, 2000, 3)
    assert got[0]["parity_ok"]


def test_two_words_with_odd_parity_and_4_bit_gap():
    w1 = odd_word(0x0000_0001)
    w2 = odd_word(0x1234_5678)
    wa, wb = simulate([w1, w2])
    got = decode(wa, wb)
    assert [g["bits"] for g in got] == [wire_bits(w1), wire_bits(w2)]
    assert all(g["parity_ok"] for g in got)
    # word starts 32 bits + 4 bit times apart: exact at 60 MHz
    assert got[1]["start"] - got[0]["start"] == PERIOD


def test_negative_stretched_pulse_is_rejected():
    wa, wb = simulate([ANCHOR])
    s = _start(wa, wb) + 6 * BIT
    bad = list(wa)
    bad[s + PULSE:s + PULSE + 30] = [1] * 30        # pulse runs 0.5 us into the null
    with pytest.raises(ValueError):
        decode(bad, wb)


def test_negative_invalid_symbol_is_rejected():
    wa, wb = simulate([ANCHOR])
    s = _start(wa, wb) + 3 * BIT
    bad_a, bad_b = list(wa), list(wb)
    for x in range(s, s + PULSE):
        bad_a[x] = 1
        bad_b[x] = 1
    with pytest.raises(ValueError):
        decode(bad_a, bad_b)


def test_negative_wrong_parity_is_reported():
    wa, wb = simulate([ANCHOR])
    s = _start(wa, wb) + 12 * BIT                    # bit 13: swap the A and B pulses
    bad_a, bad_b = list(wa), list(wb)
    for x in range(s, s + PULSE):
        bad_a[x], bad_b[x] = wb[x], wa[x]
    got = decode(bad_a, bad_b)
    assert got and got[0]["parity_ok"] is False


def _start(wa, wb):
    return next(x for x in range(len(wa)) if wa[x] or wb[x])
