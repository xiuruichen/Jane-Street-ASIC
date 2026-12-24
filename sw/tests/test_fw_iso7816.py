"""ISO/IEC 7816-3 T=0 character receiver (reader side, I/O on P0) on the Chip model at 60 MHz.

The card is a model written from ISO/IEC 7816-3 (character frame, error signalling) and the
timing given in ETSI TS 102 221 (as quoted in public copies). The card, trace decoder and checks
share no code or constants with the firmware.

Facts used (public sources; section numbers unverified):
  character = start bit (0), 8 data bits LSB first, even parity bit, guard; direct convention.
  TS = 0x3B in direct convention: on the line (H)LHHLHHHLLH with the parity H included.
  error signal: I/O driven L from (10.5 +- 0.2) etu after the start bit leading edge, held 1 to 2 etu;
  the card checks the line at 11 +- 0.2 etu and resends after a minimum delay of 2 etu.
  1 etu = 372 card clks; card CLK 3.75 MHz (60 MHz / 16), so 1 etu = 5952 engine clks.
"""
import pytest

from fw_helpers import Bench, build, fw_source
from lyrebird.trace import have_sigrok, scaled_rate, sigrok, write_vcd
from lyrebird.asm import assemble

F = 60_000_000
ETU = 5952
NEEDS = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
TS_LINE = "LHHLHHHLLH"          # start, 8 data LSB first, parity (H = 1), for TS = 0x3B; from the public
                                # NXP AN4453 note (HLHHLHHHLLH with idle H in front)
ATR = [0x3B, 0x02, 0x13, 0x25]   # constructed for the test (not read from a card)


class Card:
    """T=0 card. ``plan`` is a list of (byte, bad_parity)."""

    def __init__(self, plan):
        self.plan = list(plan)
        self.armed = False
        self.next_at = None
        self.cur = None
        self.cycle = 0
        self.card_low = 0
        self.reader_low = 0
        self.io = 1
        self.starts = []

    @staticmethod
    def levels(byte, bad):
        bits = [(byte >> k) & 1 for k in range(8)]
        p = (sum(bits) & 1) ^ (1 if bad else 0)
        return [0] + bits + [p, 1, 1]

    def arm(self, delay):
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
            t, lv, _ = self.cur
            e = (cycle - t) // ETU
            if 0 <= e < len(lv):
                self.card_low = int(lv[e] == 0)
            if cycle == t + 11 * ETU:
                if self.reader_low:
                    self.plan.insert(0, (self.cur[2], False))
                    self.next_at = t + 13 * ETU
                else:
                    self.next_at = t + 12 * ETU
            if cycle == t + 12 * ETU:
                self.cur = None
        self.io = int(not (self.card_low or self.reader_low))
        b.set_in(0, self.io)


def run(plan, words, prog=None, first_delay=3 * ETU, limit=3_000_000):
    prog = prog or build("iso7816_t0_rx.pasm")
    b = Bench()
    card = Card(plan)
    b.add_net("io", lambda _b: card.io)
    b.add_net("rdr", lambda _b: card.reader_low)
    b.devices.append(card)
    b.load(0, prog, rx_ring=(0, 32))
    b.host.start(1)
    b.run(4000)
    card.arm(first_delay)
    got = b.drain_rx(0, words, limit=limit)
    b.run(2 * ETU)
    return b, card, got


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
    """Independent decoder: [(start clk, byte, parity_ok)] from an error-free I/O trace."""
    level = level_fn(changes)
    out, last_end = [], -1
    for cyc, val in changes:
        if val != 0 or cyc < last_end:
            continue
        bits = [level(cyc + int((k + 0.5) * ETU)) for k in range(10)]
        if bits[0] != 0:
            continue
        out.append((cyc, sum(bit << k for k, bit in enumerate(bits[1:9])), sum(bits[1:10]) % 2 == 0))
        last_end = cyc + 12 * ETU
    return out


def reader_windows(changes):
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
    v = level_fn(changes)(t)
    kept = [x for x in changes if not (t <= x[0] <= t + dur)]
    return sorted(kept + [(t, 1 - v), (t + dur, v)])


def test_ts_line_pattern_literal():
    """Recorded I/O for TS = 0x3B equals the published line pattern, sampled per etu."""
    b, card, got = run([(0x3B, False)], 2)
    level = level_fn(b.rec.changes["io"])
    s = card.starts[0]
    seen = "".join("H" if level(s + int((k + 0.5) * ETU)) else "L" for k in range(10))
    assert seen == TS_LINE
    assert got == [0x3B, 0]


def test_mixed_parity_stream_both_error_branches():
    plan = [(0x3B, False), (0x13, True), (0x55, True), (0x25, False)]
    b, card, got = run(plan, 12)
    # 0x13 has odd data ones (error via fall-through); 0x55 has even data ones (error via jump)
    assert got == [0x3B, 0, 0x13, 1, 0x13, 0, 0x55, 1, 0x55, 0, 0x25, 0]
    wins = reader_windows(b.rec.changes["rdr"])
    assert len(wins) == 2
    check_error_window(wins[0], card.starts[1])
    check_error_window(wins[1], card.starts[3])
    assert card.starts[2] - card.starts[1] == 13 * ETU
    assert card.starts[4] - card.starts[3] == 13 * ETU


def test_atr_characters_good_parity():
    b, card, got = run([(x, False) for x in ATR], 8)
    assert got == [v for x in ATR for v in (x, 0)]
    assert reader_windows(b.rec.changes["rdr"]) == []
    assert [c[1] for c in card_chars(b.rec.changes["io"])][:4] == ATR


@NEEDS
def test_sigrok_uart_even_parity_decodes_atr(tmp_path):
    b, card, got = run([(x, False) for x in ATR], 8)
    vcd = tmp_path / "io.vcd"
    write_vcd(vcd, b.rec, ["io"], start=card.starts[0] - ETU)
    out = sigrok(vcd, f"uart:rx=io:baudrate={scaled_rate(F / ETU):.0f}:data_bits=8:parity=even:stop_bits=1",
                 "uart=rx-data")
    assert [int(t, 16) for _, t in out][:4] == ATR


def test_parity_error_signalled_at_10_5_etu_and_resent():
    b, card, got = run([(0x55, True)], 4)
    assert got == [0x55, 1, 0x55, 0]
    wins = reader_windows(b.rec.changes["rdr"])
    assert len(wins) == 1
    check_error_window(wins[0], card.starts[0])
    assert card.starts[1] - card.starts[0] == 13 * ETU


def test_good_character_not_signalled():
    b, card, got = run([(0xA5, False)], 2)
    assert got == [0xA5, 0]
    assert reader_windows(b.rec.changes["rdr"]) == []


def test_negative_firmware_late_error_fails_window_check():
    """The real firmware with one etu (16 ticks) more before the error drive must fail the window check.
    A one-tick shift (0.06 etu) is inside the +-0.2 etu tolerance and is not a fault."""
    src = fw_source("iso7816_t0_rx.pasm")
    assert "nop [14]" in src
    late = assemble(src.replace("nop [14]", "nop [30]"))
    b, card, got = run([(0x55, True)], 4, prog=late)
    wins = reader_windows(b.rec.changes["rdr"])
    assert len(wins) == 1
    with pytest.raises(AssertionError):
        check_error_window(wins[0], card.starts[0])


def test_negative_checker_rejects_short_error_signal():
    start = 1000
    with pytest.raises(AssertionError):
        check_error_window((start + int(10.5 * ETU), start + int(10.5 * ETU) + ETU // 4), start)


def test_negative_planted_data_fault_changes_decoded_byte():
    b, card, got = run([(0x3B, False)], 2)
    changes = b.rec.changes["io"]
    assert card_chars(changes)[0][1] == 0x3B
    assert card_chars(perturb(changes, card.starts[0] + int(4.5 * ETU), ETU))[0][1] != 0x3B
