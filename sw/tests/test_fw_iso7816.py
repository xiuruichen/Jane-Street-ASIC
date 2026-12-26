"""Smart card T=0 character receiver (``iso7816_t0_rx.pasm``) against a card model.

The card follows ETSI TS 102 221 V18.4.0, clauses 7.2.1 and 7.2.2.4 (ISO/IEC 7816-3 itself was not read): start bit
low, 8 data bits (direct convention: high = 1, least significant bit first), even parity; the error signal starts
10.5 +-0.2 etu after the start edge and lasts 1 to 2 etu; the card looks for it at 11 +-0.2 etu and repeats the
character at least 2 etu later. The receiver must sample each bit in the middle +-0.2 etu.
"""
import pytest

from fw_helpers import Bench, fw_source
from lyrebird.asm import assemble

ETU = 5952                      # 372 periods of a 3.75 MHz card clock at 60 MHz


class Card:
    """Sends ``plan`` = [(byte, first try has a wrong parity bit)], one character every ``guard`` etu.

    ``skew`` moves the bit edges alternately late and early by this part of an etu."""

    def __init__(self, plan, etu=ETU, guard=12, skew=0.0, first=20000):
        self.etu, self.guard, self.skew = etu, guard, skew
        self.todo = list(plan)
        self.at, self.levels, self.byte = first, None, None
        self.starts, self.signals, self.looked = [], [], []
        self.low = 0
        self.line = [(0, 1)]        # (cycle, level) at every change

    def __call__(self, b, cycle):
        low = int(b.driven(0) and not b.pin(0))
        if low != self.low:
            self.signals.append(cycle)
            self.low = low
        if self.levels is None and self.todo and cycle >= self.at:
            self.byte, bad = self.todo.pop(0)
            bits = [self.byte >> k & 1 for k in range(8)]
            self.levels = [0, *bits, sum(bits) % 2 ^ bad]
            self.starts.append(cycle)
        level = 1
        if self.levels is not None:
            t = (cycle - self.starts[-1]) / self.etu
            k = int(t)
            if k and t - k < self.skew and k % 2:       # odd edges late
                k -= 1
            elif k % 2 and t - k > 1 - self.skew:       # even edges early
                k += 1
            if k < 10:
                level = self.levels[k]
            if t >= 11 and len(self.looked) < len(self.starts):
                self.looked.append(low)
                self.at = self.starts[-1] + (13 if low else self.guard) * self.etu
                if low:
                    self.todo.insert(0, (self.byte, 0))
                self.levels = None
        level = int(level and not low)
        if level != self.line[-1][1]:
            self.line.append((cycle, level))
        b.set_in(0, level)


def run(plan, src=None, words=None, **card):
    card = Card(plan, **card)
    b = Bench()
    b.devices.append(card)
    b.load(0, assemble(src or fw_source("iso7816_t0_rx.pasm")), rx_ring=(0, 64))
    b.host.start(1)
    got = b.drain_rx(0, words or len(plan) + sum(bad for _, bad in plan), limit=20000 + 16 * ETU * (2 * len(plan) + 2))
    b.run(2 * ETU)
    return card, got


def expected(plan):
    out = []
    for byte, bad in plan:
        p = bin(byte).count("1") % 2
        out += [byte | (p ^ 1) << 8 | 1 << 9] * bad + [byte | p << 8]
    return out


def check_signals(card, count):
    """Each error signal starts and ends inside the limits of clause 7.2.2.4."""
    assert len(card.signals) == 2 * count
    assert sum(card.looked) == count
    bad = [s for s, seen in zip(card.starts, card.looked) if seen]
    for start, a, b in zip(bad, card.signals[::2], card.signals[1::2]):
        assert 10.3 <= (a - start) / card.etu <= 10.7
        assert 1 <= (b - a) / card.etu <= 2


GOOD = [(0x3B, 0), (0x00, 0), (0xFF, 0), (0x01, 0), (0x80, 0), (0xA5, 0)]
MIXED = [(0x3B, 0), (0x13, 1), (0x55, 1), (0x25, 0), (0xFF, 1), (0x00, 1), (0x80, 0)]


def test_first_character_on_the_line():
    """The card model itself: TS = 3B is LHHLHHHLLH on the line in direct convention."""
    card, got = run([(0x3B, 0)])
    edges = [(c, v) for c, v in card.line if c >= card.starts[0]]
    middles = [card.starts[0] + ETU * k + ETU // 2 for k in range(10)]
    assert "".join("LH"[[v for c, v in edges if c <= m][-1]] for m in middles) == "LHHLHHHLLH"
    assert got == [0x3B | 1 << 8]


def test_good_characters_12_etu_apart():
    card, got = run(GOOD)
    assert got == expected(GOOD)
    assert card.signals == []


def test_parity_errors_are_signalled_and_the_repeat_is_received():
    card, got = run(MIXED)
    assert got == expected(MIXED)
    check_signals(card, 4)


@pytest.mark.parametrize("rate", [0.99, 1.01])
def test_card_clock_1_percent_off(rate):
    card, got = run(MIXED, etu=ETU * rate)
    assert got == expected(MIXED)
    check_signals(card, 4)


def test_edges_moved_by_0_2_etu():
    card, got = run(MIXED, skew=0.2)
    assert got == expected(MIXED)
    check_signals(card, 4)


def test_inverse_convention_is_reported_as_an_error():
    """TS of a card with inverse convention: LHHLLLLLLH on the line."""
    card, got = run([(0x03, 1)], words=2)
    assert got[0] >> 9 == 1


FAULTS = {
    "MSB first": ("in_shift_right=1", "in_shift_right=0"),
    "odd parity": ("    set y, 0", "    set y, 1"),
    "7 data bits": ("    set x, 8\n", "    set x, 7\n"),
    "bits 6 % short": ("jmp x-- bit [12]", "jmp x-- bit [11]"),
    "samples 0.3 etu late": ("[22]", "[27]"),
    "samples 0.3 etu early": ("[22]", "[17]"),
    "error signal 0.3 etu late": ("    mov pindirs, y ", "    nop [4]\n    mov pindirs, y "),
    "error signal 0.8 etu": ("[15]", "[7]"),
    "error signal 2.1 etu": ("[15]", "[28]"),
    "no error signal": ("mov pindirs, y", "nop"),
    "error signal for good characters": ("mov pindirs, y", "mov pindirs, ~y"),
}


@pytest.mark.parametrize("name", FAULTS)
def test_faults_in_the_program_are_seen(name):
    old, new = FAULTS[name]
    src = fw_source("iso7816_t0_rx.pasm")
    assert old in src
    src = src.replace(old, new)
    try:
        card, got = run(MIXED, src=src, skew=0.2)
        assert got == expected(MIXED)
        check_signals(card, 4)
    except (AssertionError, TimeoutError):
        return
    pytest.fail("fault not seen")
