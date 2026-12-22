"""DCC transmitter firmware (``dcc_tx.pasm``) against an independent NMRA S-9.1 / S-9.2 decoder.
Real 60 MHz clock.

Oracle: ``decode_packets`` reads only the edge timestamps of P0. It classifies every half bit by its width (a 1 is
58 us, accepted 52 to 64 us; a 0 is at least 90 us and at most 10 ms), requires both halves of a bit to match (within
6 us for a 1, 12 us for a 0, as the standard allows), looks for a preamble of at least 10 ones followed by a start
bit 0, reads the bytes with their separator bits (0 = another byte follows, 1 = packet end) and checks the error
detection byte (XOR of the others). The complementary booster input P1 must be the inverse of P0 at all times. The
exact widths (3480 and 6000 clks) are checked against the standard's nominal values on top of the tolerance bands."""
import pytest

from fw_helpers import Bench, build, fw_source
from lyrebird.asm import assemble
from lyrebird.trace import F_CLK

US = F_CLK // 1_000_000


def xor_byte(data):
    r = 0
    for d in data:
        r ^= d
    return r


def packet(*data):
    """A DCC packet: the data bytes and the error detection byte."""
    return list(data) + [xor_byte(data)]


def run(packets, clks, source=None):
    prog = build("dcc_tx.pasm") if source is None else assemble(source)
    b = Bench(n=1)
    b.add_net("p0", lambda b: b.pin(0))
    b.add_net("p1", lambda b: b.pin(1))
    b.load(0, prog, tx_ring=(0, 64))
    words = [x for p in packets for x in [len(p)] + p]
    b.host.tx_push(0, words)
    b.host.start(1)
    b.run(clks)
    return b


def half_widths(rec):
    ch = [(c, v) for c, v in rec.changes["p0"]]
    ch = [(c, v) for (c, v), (_, pv) in zip(ch[1:], ch) if v != pv]       # real transitions
    return [(c1 - c0) / US for (c0, _), (c1, _) in zip(ch, ch[1:])], ch


def decode_packets(widths, pre=None):
    """Packets [[bytes]] from the half bit widths in us; raises AssertionError on a malformed stream."""
    bits = []
    for i in range(0, len(widths) - 1, 2):
        a, b = widths[i], widths[i + 1]
        if 52 <= a <= 64 and 52 <= b <= 64 and abs(a - b) <= 6:
            bits.append(1)
        elif 90 <= a <= 10_000 and 90 <= b <= 10_000 and abs(a - b) <= 12:
            bits.append(0)
        else:
            raise AssertionError(f"bad bit halves {a:.1f} us and {b:.1f} us at bit {i // 2}")
    packets, i, ones = [], 0, 0
    while i < len(bits):
        if bits[i] == 1:
            ones += 1
            i += 1
            continue
        if ones < 10:
            raise AssertionError(f"preamble of {ones} ones before bit {i}")
        if pre is not None:
            pre.append(ones)
        ones, i = 0, i + 1                                   # the packet start bit is consumed
        data = []
        while True:
            if i + 8 > len(bits):
                return packets                               # the capture ends inside a packet
            data.append(sum(b << (7 - k) for k, b in enumerate(bits[i:i + 8])))
            i += 8
            if i >= len(bits):
                return packets
            sep, i = bits[i], i + 1
            if sep == 1:                                     # packet end bit
                break
        assert xor_byte(data[:-1]) == data[-1], f"error detection byte wrong in {data}"
        packets.append(data)
    return packets


def preamble_lengths(widths):
    """Preamble ones before every packet start bit (the packet end bit is not part of them)."""
    pre: list[int] = []
    decode_packets(widths, pre)
    return pre


PKTS = [packet(0x03, 0x3F), packet(0xC1, 0x23, 0x45), packet(0xFF, 0x00), packet(0x2A, 0x80 | 0x20 | 3, 0x00, 0x55)]


def test_packets_decode_with_correct_error_bytes():
    b = run(PKTS, 1_600_000)
    widths, _ = half_widths(b.rec)
    assert decode_packets(widths) == PKTS[:len(decode_packets(widths))]
    assert len(decode_packets(widths)) >= 3


def test_bit_timing_is_the_nominal_58_and_100_us():
    b = run(PKTS[:2], 1_000_000)
    widths, _ = half_widths(b.rec)
    ones = [w for w in widths if w < 70]
    zeros = [w for w in widths if w >= 70]
    assert ones and zeros
    assert all(abs(w - 58) <= 0.05 for w in ones), sorted(set(ones))
    assert all(abs(w - 100) <= 0.05 for w in zeros), sorted(set(zeros))


def test_every_packet_has_at_least_14_preamble_ones():
    b = run(PKTS[:3], 1_200_000)
    widths, _ = half_widths(b.rec)
    lens = preamble_lengths(widths)
    assert len(lens) >= 3
    assert lens[:3] == [14, 14, 14], lens


def test_booster_inputs_are_complementary():
    b = run(PKTS[:2], 800_000)
    p0, p1 = b.rec.changes["p0"], b.rec.changes["p1"]
    t0 = next(c for c, v in p0 if v == 1)
    for c, v in p1:
        if c >= t0:
            assert v == 1 - b.rec.level_at("p0", c), c
    for c, v in p0:
        if c >= t0:
            assert b.rec.level_at("p1", c) == 1 - v, c


@pytest.mark.parametrize("n", [2, 3, 4, 5, 6])
def test_packet_lengths_two_to_six_bytes(n):
    data = [0x11 * (k + 1) & 0xFF for k in range(n - 1)]
    p = packet(*data)
    b = run([p, p], 600_000 + 100_000 * n)
    widths, _ = half_widths(b.rec)
    got = decode_packets(widths)
    assert got and got[0] == p, (got, p)


FAULTS = {
    "preamble of 12 ones": ("    set y, 13", "    set y, 11"),
    "one half too short (50 us)": ("    set pins, 1 [28]                ; a 1: 29 ticks high", "    set pins, 1 [24]                ; a 1: 29 ticks high"),
    "zero too short (80 us)": ("    set pins, 1 [24]                ; a 0: 50 ticks high\n    nop [24]", "    set pins, 1 [19]                ; a 0: 50 ticks high\n    nop [19]"),
    "start bit too short": ("    nop [31]\n    nop [11]\n", "    nop [31]\n"),
    "end bit is a zero": ("    one 24                          ; packet end bit: 25 + pull, mov, sub, set = 29 ticks low", "    set pins, 1 [24]\n    nop [24]\n    set pins, 2 [24]\n    nop [24]"),
    "last bit loop tick missing": ("    nop                             ; the same four ticks as the bit loop\n    nop\n", "    nop\n"),
    "one byte too many": ("    sub x, 1                        ; bytes - 1 for the loop test\n", ""),
    "bit order reversed": ("    out_shift_right=0 in_shift_right=0\n", "    out_shift_right=1 in_shift_right=0\n"),
}


def scenario(source):
    b = run(PKTS, 1_600_000, source=source)
    widths, _ = half_widths(b.rec)
    got = decode_packets(widths)
    ok = len(got) >= 3 and got == PKTS[:len(got)]
    ok &= all(abs(w - 58) <= 0.05 for w in widths if w < 70) and all(abs(w - 100) <= 0.05 for w in widths if w >= 70)
    lens = preamble_lengths(widths)
    ok &= all(n >= 14 for n in lens)
    return bool(ok)


def test_good_firmware_passes_the_fault_scenario():
    assert scenario(fw_source("dcc_tx.pasm"))


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new = FAULTS[name]
    src = fw_source("dcc_tx.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    try:
        ok = scenario(bad)
    except Exception:
        ok = False
    assert not ok, name
