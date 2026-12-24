"""ISO/IEC 7816-3 T=0 character receiver (reader side, I/O on P0) on the Chip model at 60 MHz.

The card is a model written from ISO/IEC 7816-3 section 6.3 and the error signalling timing of
ETSI TS 102 221 (quoted in public copies of the standard). The card, the trace decoder and the
checks share no code or constants with the firmware.

Facts used (as quoted publicly):
  character = start bit (0), 8 data bits LSB first (direct convention), even parity bit, 2 etu guard;
  error signal: I/O driven L from (10.5 +- 0.2) etu after the start bit leading edge, held 1 to 2 etu;
  the card checks the line at (11 +- 0.2) etu and resends the character after a minimum delay of 2 etu.
  1 etu = 372 card clks; card CLK 3.75 MHz (60 MHz / 16), so 1 etu = 5952 engine clks.
The ATR bytes used here are constructed for the test, not read from a card.
"""
import pytest

from fw_helpers import Bench, build
from lyrebird.trace import have_sigrok, scaled_rate, sigrok, write_vcd

F = 60_000_000
ETU = 5952
NEEDS = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
ATR = [0x3B, 0x02, 0x13, 0x25]    # constructed: TS, T0, two historical bytes


class Card:
    """T=0 card. ``plan`` is a list of (byte, bad_parity). Drives P0 low for 0 bits and parity errors."""

    def __init__(self, plan):
        self.plan = list(plan)
        self.armed = False
        self.next_at = None
        self.cur = None            # (start clk, levels, byte)
        self.cycle = 0
        self.card_low = 0
        self.reader_low = 0
        self.io = 1
        self.starts = []           # clk of each character start bit the card sent

    @staticmethod
    def levels(byte, bad):
        bits = [(byte >> k) & 1 for k in range(8)]
        p = (sum(bits) & 1) ^ (1 if bad else 0)      # even parity over data + P
        return [0] + bits + [p, 1, 1]                 # start, data LSB first, parity, guard

    def arm(self, b, delay):
        self.armed = True
        self.next_at = self.cycle + delay

    def __call__(self, b: Bench, cycle: int) -> None:
        self.cycle = cycle
        self.reader_low = int(b.driven(0) and b.pin(0) == 0)
        if self.armed and self.cur is None and self.plan and cycle >= self.next_at:
            byte, bad = self.plan.pop(0)
            self.cur = (cycle, self.levels(byte, bad), byte)
            self.starts.append(cycle)
        self.card_low = 0
        if self.cur is not None:
            t, lv, byte = self.cur
            e = (cycle - t) // ETU
            if 0 <= e < len(lv):
                self.card_low = int(lv[e] == 0)
            if cycle == t + 11 * ETU:                 # card checks the error signal at 11 etu
                if self.reader_low:
                    self.plan.insert(0, (byte, False))  # resend, parity correct
                    self.next_at = t + 13 * ETU
                else:
                    self.next_at = t + 12 * ETU
            if cycle == t + 12 * ETU:
                self.cur = None
        self.io = int(not (self.card_low or self.reader_low))
        b.set_in(0, self.io)


def run(plan, words, first_delay=3 * ETU, limit=3_000_000):
    prog = build("iso7816_t0_rx.pasm")
    b = Bench()
    card = Card(plan)
    b.add_net("io", lambda _b: card.io)
    b.add_net("rdr", lambda _b: card.reader_low)
    b.devices.append(card)
    b.load(0, prog, rx_ring=(0, 32))
    b.host.start(1)
    b.run(4000)                                  # firmware is now waiting for a start edge
    card.arm(b, first_delay)
    got = b.drain_rx(0, words, limit=limit)
    b.run(2 * ETU)
    return b, card, got


# -- independent trace decoder ----------------------------------------------------------------
def level_fn(changes):
    def level(c):
        v = 1
        for cyc, val in changes:
            if cyc > c:
                break
            v = val
        return v
    return level


def card_chars(changes):
    """Characters decoded from the I/O trace: [(start clk, byte, parity_ok)].

    Each character is sampled at the centre of its etu (start, 8 data, parity).
    Only valid on traces without a reader error signal."""
    level = level_fn(changes)
    out, last_end = [], -1
    for cyc, val in changes:
        if val != 0 or cyc < last_end:
            continue
        bits = [level(cyc + int((k + 0.5) * ETU)) for k in range(10)]
        if bits[0] != 0:
            continue
        byte = sum(bit << k for k, bit in enumerate(bits[1:9]))
        out.append((cyc, byte, sum(bits[1:10]) % 2 == 0))
        last_end = cyc + 12 * ETU
    return out


def reader_windows(changes):
    """(start, end) clks of each reader error signal, from the reader drive net."""
    wins, start = [], None
    for cyc, val in changes:
        if val == 1 and start is None:
            start = cyc
        elif val == 0 and start is not None:
            wins.append((start, cyc))
            start = None
    return wins


def check_error_window(win, char_start):
    s, e = win
    t0 = (s - char_start) / ETU
    length = (e - s) / ETU
    assert 10.3 <= t0 <= 10.7, f"error signal starts at {t0:.3f} etu"
    assert 1.0 <= length <= 2.0, f"error signal lasts {length:.3f} etu"


def perturb(changes, t, dur):
    """Invert the line for ``dur`` clks from ``t`` (a planted single-bit fault in the trace)."""
    v = level_fn(changes)(t)
    kept = [x for x in changes if not (t <= x[0] <= t + dur)]
    kept += [(t, 1 - v), (t + dur, v)]
    return sorted(kept)


# -- tests -------------------------------------------------------------------------------------
def test_atr_characters_good_parity():
    b, card, got = run([(x, False) for x in ATR], 2 * len(ATR))
    assert got == [v for x in ATR for v in (x, 0)]
    assert reader_windows(b.rec.changes["rdr"]) == []


def test_own_decoder_reads_constructed_atr():
    b, card, got = run([(x, False) for x in ATR], 2 * len(ATR))
    chars = card_chars(b.rec.changes["io"])
    assert [c[1] for c in chars][:len(ATR)] == ATR
    assert all(ok for _, _, ok in chars[:len(ATR)])


@NEEDS
def test_sigrok_uart_even_parity_decodes_atr(tmp_path):
    b, card, got = run([(x, False) for x in ATR], 2 * len(ATR))
    vcd = tmp_path / "io.vcd"
    write_vcd(vcd, b.rec, ["io"], start=card.starts[0] - ETU)
    out = sigrok(vcd, f"uart:rx=io:baudrate={scaled_rate(F / ETU):.0f}:data_bits=8:parity=even:stop_bits=1",
                 "uart=rx-data")
    assert [int(t, 16) for _, t in out][:len(ATR)] == ATR


def test_parity_error_signalled_at_10_5_etu_and_resent():
    b, card, got = run([(0x55, True)], 4)
    assert got == [0x55, 1, 0x55, 0]              # first attempt flagged, resend good
    wins = reader_windows(b.rec.changes["rdr"])
    assert len(wins) == 1
    check_error_window(wins[0], card.starts[0])
    assert card.starts[1] - card.starts[0] == 13 * ETU


def test_good_character_not_signalled():
    b, card, got = run([(0xA5, False)], 2)
    assert got == [0xA5, 0]
    assert reader_windows(b.rec.changes["rdr"]) == []


def test_negative_window_check_rejects_late_error_signal():
    start = 1000
    with pytest.raises(AssertionError):
        check_error_window((start + int(11.5 * ETU), start + int(13.0 * ETU)), start)


def test_negative_window_check_rejects_short_error_signal():
    start = 1000
    with pytest.raises(AssertionError):
        check_error_window((start + int(10.5 * ETU), start + int(10.5 * ETU) + ETU // 4), start)


def test_negative_planted_data_fault_changes_decoded_byte():
    b, card, got = run([(0x3B, False)], 2)
    changes = b.rec.changes["io"]
    assert card_chars(changes)[0][1] == 0x3B
    bad = perturb(changes, card.starts[0] + int(4.5 * ETU), ETU)   # data bit 3
    assert card_chars(bad)[0][1] != 0x3B
