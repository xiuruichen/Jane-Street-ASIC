"""KNX TP1 telegram transmitter (knx_tp1_tx.pasm), checked by an independent UART decoder.

Spec (secondary, unverified; see the program header): 9600 bit/s, 8 data bits LSB first, even parity,
1 stop bit, idle high, start bit low. The telegram bytes below are arbitrary test data; the checksum
is supplied by the host and is not checked here (the test checks the bytes the host sent).

Decoder: reads the pin edges only. Every edge must lie within 1 clk of the bit-cell grid anchored at
the first falling edge (start bit). A byte is start (0) + 8 data bits LSB first + even parity + 1 stop
bit (1). The parity rule is written out here, not taken from the program.

Scaled clock: 960 kHz, so the divider is 100 clk per bit. The 60 MHz build is checked by divider
(6250 clk per bit).
"""
import pytest

from fw_helpers import Bench, build
from lyrebird.asm import assemble
from fw_helpers import fw_source

SCALE_FCLK = 960_000
BAUD = 9_600
PIN = 14
TOL = 1
BITS_PER_BYTE = 11                     # start + 8 data + parity + 1 stop

# Test telegram: control, source (2), destination (2), NPCI/length, one data byte, checksum (host side)
TELEGRAM = [0xBC, 0x11, 0x01, 0x09, 0x01, 0x60, 0x80, 0x00]


def simulate(frames, fclk=SCALE_FCLK):
    prog = build("knx_tp1_tx.pasm", FCLK=fclk)
    words = [b for f in frames for b in f]
    div = fclk // BAUD
    n = 2000 + len(words) * BITS_PER_BYTE * div + 4000
    b = Bench(f_clk=fclk)
    b.add_net("bus", lambda bb: bb.pin(PIN))
    b.load(0, prog, tx_ring=(0, 64))
    b.host.tx_push(0, words)
    b.host.start(1)
    b.run(n)
    return list(b.rec.changes["bus"]), div


def level_at(changes, clk):
    lv = 1
    for c, v in changes:
        if c <= clk:
            lv = v
        else:
            break
    return lv


def decode(changes, fclk, nbytes):
    """Independent KNX TP1 byte decoder. Returns nbytes data bytes, raising ValueError on any violation."""
    bit = fclk / BAUD
    starts = [c for c, v in changes if v == 0 and c > 0]
    if not starts:
        raise ValueError("no start bit")
    t0 = starts[0]
    for clk, v in changes:
        if clk < t0:
            continue
        k = (clk - t0) / bit
        if abs(k * bit - round(k) * bit) > TOL:
            raise ValueError(f"edge at {clk} off the bit grid")
    out, pos = [], 0
    while len(out) < nbytes:
        start = t0 + pos * bit
        if level_at(changes, start + bit / 2) != 0:
            pos += 1
            if pos > 10 ** 6:
                raise ValueError("no start bit")
            continue
        bits = [level_at(changes, start + (i + 0.5) * bit) for i in range(11)]
        data = bits[1:9]
        byte = sum(d << i for i, d in enumerate(data))
        parity = bits[9]
        if (sum(data) + parity) % 2 != 0:
            raise ValueError(f"even parity violated for byte {byte:#04x}")
        if bits[10] != 1:
            raise ValueError("stop bit not high")
        out.append(byte)
        pos += 11
    return out


def test_telegram_bytes_decode_exact():
    changes, div = simulate([TELEGRAM])
    assert decode(changes, SCALE_FCLK, len(TELEGRAM)) == TELEGRAM


def test_two_telegrams_back_to_back_gapless():
    t2 = [0xB0, 0x11, 0x02, 0x0A, 0x03, 0xE1, 0x00, 0x2F]
    changes, div = simulate([TELEGRAM, t2])
    assert decode(changes, SCALE_FCLK, 16) == TELEGRAM + t2


def test_default_60_mhz_build_has_6250_clk_bit():
    prog = assemble(fw_source("knx_tp1_tx.pasm"))
    assert prog.config.div_int == 6250
    assert 60_000_000 // BAUD == 6250


def test_negative_edge_moved_is_rejected():
    changes, div = simulate([TELEGRAM])
    out = list(changes)
    # move the first edge after the start bit by 3 clk (beyond TOL)
    t0 = next(c for c, v in out if v == 0 and c > 0)
    for i in range(len(out)):
        if out[i][0] > t0:
            out[i] = (out[i][0] + 3, out[i][1])
            break
    with pytest.raises(ValueError):
        decode(out, SCALE_FCLK, len(TELEGRAM))


def test_negative_data_bit_flipped_fails_parity():
    changes, div = simulate([TELEGRAM])
    bit = SCALE_FCLK / BAUD
    # invert the level of data bit 0 of byte 0 (cell 1) for its whole cell
    t0 = next(c for c, v in changes if v == 0 and c > 0)
    s = t0 + bit * 1
    e = s + bit
    def at(clk):
        lv = 1
        for c, v in changes:
            if c <= clk:
                lv = v
            else:
                break
        return lv
    flipped = [(c, v) for c, v in changes if not (s <= c < e)]
    flipped += [(int(s), 1 - at(s - 1)), (int(e), at(int(e)))]
    flipped.sort()
    with pytest.raises(ValueError, match="parity"):
        decode(flipped, SCALE_FCLK, len(TELEGRAM))
