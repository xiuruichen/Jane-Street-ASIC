"""SMPTE 12M LTC transmitter (smpte_ltc.pasm), checked by an independent decoder.

Spec: SMPTE 12M-1-2008 (text read from the public PDF, extracted with pypdf):
  * Section 9.1: 80-bit codeword, bit 0 transmitted first; one codeword per frame at 30 fps.
  * Section 9.3: biphase mark. A transition at every bit-cell boundary; a logical 1 has a
    second transition at the cell midpoint; a logical 0 has none.
  * Section 9.4: bit rate Fe = 80 x Ff. At 30 fps that is 2400 bit/s (25000 clk per cell at 60 MHz).
  * Table 2 (time address): frame units bits 0-3 (1,2,4,8), frame tens 8-9 (10,20),
    seconds units 16-19, seconds tens 24-26 (10,20,40), minutes units 32-35, minutes tens 40-42,
    hours units 48-51, hours tens 56-57 (10,20). Least significant bit of each BCD digit first.
  * Table 3 (30-frame column): drop frame 10, colour frame 11, polarity correction 27,
    binary group flags BGF0 43, BGF1 58, BGF2 59.
  * Table 4 (binary groups, user bits): 4-7, 12-15, 20-23, 28-31, 36-39, 44-47, 52-55, 60-63.
  * Table 5 (sync word): bit 64 = 0, 65 = 0, 66-77 = 1, 78 = 0, 79 = 1.
  * Section 9.2.3: the polarity correction bit is 1 when the number of logical zeros in bits 0-63
    (excluding bit 27) is odd, else 0.

The firmware does the cell timing and modulation; the host supplies the 80 bits (see the header of
smpte_ltc.pasm). The decoder below reads only the pin edge times and the literal tables above. It
does not read the program, its defines or the host packing helpers.

Scaled clock: 600 kHz, so the tick is 5 clk and one bit cell is 250 clk (the 60 MHz build is checked
separately: div 500 and a 25000-clk cell). Timing tolerance: each edge within 1 clk of its grid
point (half cell 125 clk).
"""
import pytest

from fw_helpers import Bench, build, ticks_clks

SCALE_FCLK = 600_000
PIN = 14
BIT_RATE = 2400                     # section 9.4: 80 x 30 fps
TOL = 1                             # clk
FRAME_BITS = 80
SYNC = [0, 0] + [1] * 12 + [0, 1]   # bits 64..79, Table 5
FIELDS = {                          # Table 2: name -> (positions, weights)
    "frames": ([0, 1, 2, 3], [1, 2, 4, 8]),
    "frames_tens": ([8, 9], [10, 20]),
    "seconds": ([16, 17, 18, 19], [1, 2, 4, 8]),
    "seconds_tens": ([24, 25, 26], [10, 20, 40]),
    "minutes": ([32, 33, 34, 35], [1, 2, 4, 8]),
    "minutes_tens": ([40, 41, 42], [10, 20, 40]),
    "hours": ([48, 49, 50, 51], [1, 2, 4, 8]),
    "hours_tens": ([56, 57], [10, 20]),
}
POLARITY = 27
FLAGS = {"drop": 10, "colour": 11, "bgf0": 43, "bgf1": 58, "bgf2": 59}   # Table 3, 30 fps
USER_GROUPS = [range(4, 8), range(12, 16), range(20, 24), range(28, 32),
               range(36, 40), range(44, 48), range(52, 56), range(60, 64)]  # Table 4


def host_codeword(hh, mm, ss, ff, user, colour=1, drop=0):
    """Host side: one 80-bit codeword (bit 0 first) with the polarity bit set by Section 9.2.3."""
    bits = [0] * FRAME_BITS
    values = {"frames": ff % 10, "frames_tens": ff // 10 * 10, "seconds": ss % 10,
              "seconds_tens": ss // 10 * 10, "minutes": mm % 10, "minutes_tens": mm // 10 * 10,
              "hours": hh % 10, "hours_tens": hh // 10 * 10}
    for name, (pos, weights) in FIELDS.items():
        n = values[name] // weights[0]
        for j, p in enumerate(pos):
            bits[p] = (n >> j) & 1
    bits[FLAGS["drop"]] = drop
    bits[FLAGS["colour"]] = colour
    user_nibbles = [(user >> (4 * i)) & 0xF for i in range(8)]
    for group, nib in zip(USER_GROUPS, user_nibbles):
        for j, p in enumerate(group):
            bits[p] = (nib >> j) & 1
    bits[64:80] = SYNC
    zeros = sum(1 for i in range(64) if i != POLARITY and bits[i] == 0)
    bits[POLARITY] = zeros % 2
    return bits


def host_words(bits):
    """Five 32-bit words per codeword: word w holds bits 16w..16w+15 in its low 16 bits, LSB first."""
    words = []
    for w in range(len(bits) // 16):
        v = 0
        for j in range(16):
            v |= bits[16 * w + j] << j
        words.append(v)
    return words


def simulate(codewords, fclk=SCALE_FCLK, tamper=None):
    prog = build("smpte_ltc.pasm", FCLK=fclk)
    bits = []
    for cw in codewords:
        bits += cw
    cell = fclk // BIT_RATE
    n = 20000 + (len(codewords) + 1) * FRAME_BITS * cell
    b = Bench(f_clk=fclk)
    b.add_net("bus", lambda bb: bb.pin(PIN))
    b.load(0, prog, tx_ring=(0, 64))
    b.host.tx_push(0, [79] + host_words(bits))
    b.host.start(1)
    b.run(n)
    changes = list(b.rec.changes["bus"])
    if tamper is not None:
        changes = tamper(changes)
    return changes, cell


def decode(changes, fclk, count):
    """Independent biphase-mark decoder. Returns `count` codewords (lists of 80 bits).

    Every edge must lie within TOL clk of a half-cell grid point anchored at the first rising edge.
    Every cell starts with an edge. A 1 has an edge at the midpoint, a 0 has none.
    """
    cell = fclk / BIT_RATE
    half = cell / 2
    edges, level = [], 0
    for clk, v in changes:
        if v != level:
            edges.append(clk)
            level = v
    if not edges:
        raise ValueError("no edges")
    t0 = edges[0]
    halves = set()
    for e in edges:
        h = round((e - t0) / half)
        if abs(e - (t0 + h * half)) > TOL:
            raise ValueError(f"edge at {e} is off the half-cell grid by more than {TOL} clk")
        halves.add(h)
    bits = []
    for k in range(count * FRAME_BITS):
        if 2 * k not in halves:
            raise ValueError(f"cell {k} has no boundary transition")
        bits.append(1 if 2 * k + 1 in halves else 0)
    if any(h < 0 for h in halves):
        raise ValueError("edge before the first cell")
    return [bits[i * FRAME_BITS:(i + 1) * FRAME_BITS] for i in range(count)]


def check_codeword(bits):
    """Sync word (Table 5) and polarity rule (Section 9.2.3). Raises ValueError on failure."""
    if bits[64:80] != SYNC:
        raise ValueError("sync word mismatch")
    zeros = sum(1 for i in range(64) if i != POLARITY and bits[i] == 0)
    if bits[POLARITY] != zeros % 2:
        raise ValueError("polarity correction bit wrong")


def read_time(bits):
    out = {}
    for name, (pos, weights) in FIELDS.items():
        out[name] = sum(bits[p] * w for p, w in zip(pos, weights))
    out["hh"] = out["hours_tens"] + out["hours"]
    out["mm"] = out["minutes_tens"] + out["minutes"]
    out["ss"] = out["seconds_tens"] + out["seconds"]
    out["ff"] = out["frames_tens"] + out["frames"]
    out["user"] = sum(
        sum(bits[p] << j for j, p in enumerate(group)) << (4 * i) for i, group in enumerate(USER_GROUPS))
    out["colour"] = bits[FLAGS["colour"]]
    out["drop"] = bits[FLAGS["drop"]]
    return out


def test_two_codewords_decode_to_time_user_bits_and_sync():
    cws = [host_codeword(12, 34, 56, 5, 0x12345678), host_codeword(12, 34, 57, 6, 0x9ABCDEF0)]
    changes, cell = simulate(cws)
    decoded = decode(changes, SCALE_FCLK, 2)
    for got, want in zip(decoded, cws):
        assert got == want
        check_codeword(got)
    t = read_time(decoded[1])
    assert (t["hh"], t["mm"], t["ss"], t["ff"]) == (12, 34, 57, 6)
    assert t["user"] == 0x9ABCDEF0
    assert t["colour"] == 1 and t["drop"] == 0


def test_cells_and_midpoints_are_exact_within_tolerance():
    cws = [host_codeword(0, 0, 0, 0, 0), host_codeword(23, 59, 59, 29, 0xFFFFFFFF)]
    changes, cell = simulate(cws)
    edges, level = [], 0
    for clk, v in changes:
        if v != level:
            edges.append(clk)
            level = v
    t0 = edges[0]
    devs = [abs((e - t0) - round((e - t0) / (cell / 2)) * (cell / 2)) for e in edges]
    assert max(devs) <= TOL
    # consecutive boundary spacing is one cell, and no edge sits inside a cell's first half
    boundaries = [e for e in edges if (e - t0) % cell == 0]
    assert all(b - a == cell for a, b in zip(boundaries, boundaries[1:]))


def test_default_60_mhz_build_has_500_clk_tick_and_25000_clk_cell():
    prog = build("smpte_ltc.pasm")
    assert prog.config.div_int == 500
    assert ticks_clks(prog) == 500
    assert ticks_clks(prog) * 50 == 60_000_000 // BIT_RATE == 25000


def test_negative_polarity_bit_flipped_is_rejected():
    bad = host_codeword(12, 34, 56, 5, 0x0)
    bad[POLARITY] ^= 1
    changes, _ = simulate([bad])
    decoded = decode(changes, SCALE_FCLK, 1)
    with pytest.raises(ValueError, match="polarity"):
        check_codeword(decoded[0])


def test_negative_sync_word_bit_flipped_is_rejected():
    bad = host_codeword(12, 34, 56, 5, 0x0)
    bad[70] ^= 1
    changes, _ = simulate([bad])
    decoded = decode(changes, SCALE_FCLK, 1)
    with pytest.raises(ValueError, match="sync"):
        check_codeword(decoded[0])


def test_negative_stretched_half_cell_is_rejected():
    cws = [host_codeword(1, 2, 3, 4, 0)]
    cell = SCALE_FCLK // BIT_RATE

    def stretch(changes):
        # move one recorded edge by 3 clk (outside the 1 clk tolerance)
        out = list(changes)
        clk, v = out[10]
        out[10] = (clk + 3, v)
        return out

    changes, _ = simulate(cws, tamper=stretch)
    with pytest.raises(ValueError, match="grid"):
        decode(changes, SCALE_FCLK, 1)
