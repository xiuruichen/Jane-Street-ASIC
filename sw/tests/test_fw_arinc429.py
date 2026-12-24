"""ARINC 429 transmitter (``arinc429_tx.pasm``), checked by a decoder that sees only the two pins.

ARINC 429 itself was not read (it is sold). Rules from the AIM ARINC 429 Programmer's Guide v9.8.0, sections
1.2 and 1.3: 100 kbit/s +-1 %; a one (zero) is a high (low) pulse in the first half of the bit, then null;
32-bit words, at least 4 bit times of null between them; bits 1-8 label, most significant bit first; bits
9-10 SDI; data least significant bit first; bit 32 odd parity.

Example word 0xE01F4050 = label 012, data 2000, SSM 3: documentation of the Rust crate arinc429
(https://docs.rs/arinc429), where bit k of the integer is ARINC bit k + 1.
"""
import pytest

from fw_helpers import Bench, build, fw_source
from lyrebird.asm import assemble

HALF = 300                       # 5 us at 60 MHz
BIT = 2 * HALF
WORD = 32 * BIT
GAP = 4 * BIT
EXAMPLE = 0xE01F4050


def simulate(words, src=None):
    """Return the levels of line A and line B for every clk."""
    n = 34000 + len(words) * (WORD + GAP) + 6000
    b = Bench()
    b.add_net("A", lambda bb: bb.pin(14))
    b.add_net("B", lambda bb: bb.pin(15))
    b.load(0, assemble(src) if src else build("arinc429_tx.pasm"), tx_ring=(0, 32))
    b.host.tx_push(0, list(words))
    b.host.start(1)
    b.run(n)
    waves = []
    for net in ("A", "B"):
        ch, wave = b.rec.changes[net], []
        for (c, v), (nxt, _) in zip(ch, ch[1:] + [(n, 0)]):
            wave += [v] * (nxt - c)
        waves.append(wave)
    return waves


def decode(waves):
    """Return [(first clk, [32 bits])]. Every pulse and null must last exactly half a bit."""
    line = [a - b for a, b in zip(*waves)]
    if any(a and b for a, b in zip(*waves)):
        raise ValueError("both lines high")
    words, t = [], 0
    while any(line[t:]):
        start = next(x for x in range(t, len(line)) if line[x])
        if words and start - t < GAP:
            raise ValueError("gap shorter than 4 bit times")
        bits = []
        for i in range(32):
            s = start + i * BIT
            pulse, null = set(line[s:s + HALF]), set(line[s + HALF:s + BIT])
            if len(pulse) != 1 or pulse == {0} or null != {0}:
                raise ValueError(f"bit {i + 1}")
            bits.append(int(pulse == {1}))
        if sum(bits) % 2 != 1:
            raise ValueError("parity")
        words.append((start, bits))
        t = start + WORD
    return words


def as_int(bits):
    return sum(b << k for k, b in enumerate(bits))


def test_published_example_word():
    (_, bits), = decode(simulate([EXAMPLE & 0x7FFFFFFF]))
    assert as_int(bits) == EXAMPLE
    assert int("".join(map(str, bits[:8])), 2) == 0o012
    assert as_int(bits[8:10]) == 0 and as_int(bits[10:29]) == 2000 and as_int(bits[29:31]) == 3


def test_parity_gap_and_order_of_many_words():
    words = [0, 1, 3, 0x7FFFFFFF, 0x2AAAAAAA, 0x55555555, 0x40000000, 0x12345678]
    got = decode(simulate([w | (k & 1) << 31 for k, w in enumerate(words)]))    # host bit 31 has no effect
    assert [as_int(bits) & 0x7FFFFFFF for _, bits in got] == words
    assert [b - a for (a, _), (b, _) in zip(got, got[1:])] == [WORD + GAP] * (len(words) - 1)


FAULTS = {
    "MSB first": ("out_shift_right=1", "out_shift_right=0"),
    "ones on the wrong line": ("set pins, 1 [2]", "set pins, 2 [2]"),
    "31 bits": ("    set y, 31                       ; 31 bits", "    set y, 30                       ; 31 bits"),
    "even parity": ("jmp !x p1", "jmp !x p0"),
    "gap 1 us short": ("set pins, 0 [3]", "set pins, 0 [2]"),
    "pulse 20 % short": ("set pins, 2 [3]                 ; zero: pulse", "set pins, 2 [2]                 ; zero: pulse"),
    "bit rate 2 % low": ("baud=1000000", "baud=980000"),
    "parity not cleared": ("    mov isr, null\n    pull block", "    nop\n    pull block"),
}


@pytest.mark.parametrize("name", FAULTS)
def test_faults_in_the_program_are_seen(name):
    old, new = FAULTS[name]
    src = fw_source("arinc429_tx.pasm")
    assert src.count(old) == 1
    words = [0x12345678, 0x2AAAAAAB, 0]
    try:
        got = decode(simulate(words, src=src.replace(old, new)))
    except ValueError:
        return
    assert ([as_int(bits) & 0x7FFFFFFF for _, bits in got] != words
            or [b[0] - a[0] for a, b in zip(got, got[1:])] != [WORD + GAP] * 2)
