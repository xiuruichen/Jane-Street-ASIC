"""Futaba S.BUS transmitter (sbus_tx.pasm), checked by an independent UART decoder.

Spec (secondary, unverified against a Futaba primary text; see the program header): S.BUS is an
inverted 8E2 UART at 100000 baud. A 25-byte frame: 0x0F start byte, 22 data bytes carrying 16
channels of 11 bits (LSB first, channel 1 in the first bits), one flag byte, 0x00 end byte.

Decoder: reads the pin edges only. Logical bit = NOT wire level (inversion written out here). Every
edge must lie within 1 clk of a bit-cell grid point (anchored at the first rising edge). A byte is
start (logical 0) + 8 data bits LSB first + even parity + 2 stop bits (logical 1). The parity check
is the even rule written out here, not taken from the program.

Scaled clock: 6 MHz, so the divider is 60 clk per bit. The 60 MHz build is checked by divider
(600 clk per bit). Frame period is set by the host feeding the FIFO, not by the engine.
"""
import pytest

from fw_helpers import Bench, build

SCALE_FCLK = 6_000_000
BAUD = 100_000
PIN = 14
TOL = 1
BITS_PER_BYTE = 12                     # start + 8 data + parity + 2 stop
START_BYTE, END_BYTE = 0x0F, 0x00


def channels_to_data(values):
    """Host side: 16 channels of 11 bits packed LSB first into 22 bytes."""
    assert len(values) == 16
    bits = []
    for v in values:
        bits += [(v >> j) & 1 for j in range(11)]
    return [sum(bits[8 * i + j] << j for j in range(8)) for i in range(22)]


def host_frame(values, flags):
    return [START_BYTE] + channels_to_data(values) + [flags] + [END_BYTE]


def simulate(frames, fclk=SCALE_FCLK):
    prog = build("sbus_tx.pasm", FCLK=fclk)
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


def decode(changes, fclk, nbytes):
    """Independent S.BUS decoder. Returns nbytes data bytes, raising ValueError on any violation."""
    bit = fclk / BAUD
    edges, level = [], 0
    for clk, v in changes:
        if v != level:
            edges.append(clk)
            level = v
    t0 = edges[0]
    # wire level by bit cell index: every edge sits on a grid point
    for e in edges:
        k = round((e - t0) / bit)
        if abs(e - (t0 + k * bit)) > TOL:
            raise ValueError(f"edge at {e} is off the bit grid by more than {TOL} clk")
    out = []
    # wire level of each bit cell from the recorded waveform (sampled at cell centres)
    def wire_at(clk):
        lv = 0
        for c, v in changes:
            if c <= clk:
                lv = v
            else:
                break
        return lv
    for i in range(nbytes):
        cells = []
        for j in range(BITS_PER_BYTE):
            centre = t0 + (i * BITS_PER_BYTE + j + 0.5) * bit
            cells.append(1 - wire_at(round(centre)))     # logical value
        if cells[0] != 0:
            raise ValueError(f"byte {i}: start bit not 0")
        data = cells[1:9]
        parity = cells[9]
        if (sum(data) + parity) % 2 != 0:
            raise ValueError(f"byte {i}: even parity violated")
        if cells[10] != 1 or cells[11] != 1:
            raise ValueError(f"byte {i}: stop bit not 1")
        out.append(sum(d << j for j, d in enumerate(data)))
    return out


def read_channels(data):
    bits = []
    for byte in data:
        bits += [(byte >> j) & 1 for j in range(8)]
    return [sum(bits[11 * c + j] << j for j in range(11)) for c in range(16)]


def test_frame_bytes_and_channels_decode_back():
    vals = [0, 1, 1023, 2047, 992, 1000, 1500, 172, 1672, 306, 77, 2000, 1, 400, 1234, 2040]
    frame = host_frame(vals, flags=0x08)
    changes, div = simulate([frame])
    got = decode(changes, SCALE_FCLK, 25)
    assert got == frame
    assert got[0] == START_BYTE and got[-1] == END_BYTE
    assert read_channels(got[1:23]) == vals
    assert got[23] == 0x08


def test_two_frames_back_to_back_gapless():
    f1 = host_frame([i * 100 for i in range(16)], 0x00)
    f2 = host_frame([2047 - i * 50 for i in range(16)], 0x03)
    changes, div = simulate([f1, f2])
    got = decode(changes, SCALE_FCLK, 50)
    assert got == f1 + f2


def test_default_60_mhz_build_has_600_clk_bit():
    prog = build("sbus_tx.pasm")
    assert prog.config.div_int == 600
    assert 60_000_000 // BAUD == 600


def test_negative_edge_moved_is_rejected():
    frame = host_frame([5] * 16, 0)
    changes, _ = simulate([frame])
    out = list(changes)
    clk, v = out[7]
    out[7] = (clk + 3, v)
    with pytest.raises(ValueError, match="bit grid"):
        decode(out, SCALE_FCLK, 25)


def wire_from_logical_bytes(data_bytes, parity_of=None):
    """Wire waveform for the given bytes: logical start 0, data LSB first, even parity, 2 stop bits,
    then inverted for the S.BUS line. Starts at clk 0 with an idle-low line before the first start."""
    bit = SCALE_FCLK // BAUD
    logical = []
    for i, byte in enumerate(data_bytes):
        data = [(byte >> j) & 1 for j in range(8)]
        parity = bin((parity_of or data_bytes)[i]).count("1") % 2
        logical += [0] + data + [parity, 1, 1]
    wire = [1 - b for b in logical]
    changes, level = [(0, 0)], 0
    for k, w in enumerate(wire):
        if w != level:
            changes.append((k * bit + bit, w))
            level = w
    changes.append((len(wire) * bit + bit, 0))
    return changes


def test_negative_data_bit_flipped_fails_parity():
    frame = host_frame([5] * 16, 0)
    assert decode(wire_from_logical_bytes(frame), SCALE_FCLK, 25) == frame
    bad = list(frame)
    bad[1] ^= 0x01                       # one data bit of byte 1 changes: parity no longer even
    with pytest.raises(ValueError, match="parity"):
        decode(wire_from_logical_bytes(bad, parity_of=frame), SCALE_FCLK, 25)
