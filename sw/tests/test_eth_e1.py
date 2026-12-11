"""E1: 10BASE-T transmit, proven with decoders and parsers we did not write.

What is under test: ``sw/firmware/ethernet_tx.pasm`` on the 60 MHz Chip model, loaded and
started over the SPI host path. The frame is built by scapy (not by repo code), the
line trace is decoded by an edge-based Manchester decoder below (it does not sample at
fixed offsets, it measures where the edges are), the FCS is checked with ``zlib.crc32``
against the on-chip CRC32 bank's output, and the recovered MAC frame is written to a
pcap and parsed back by scapy (and by tshark when installed).

IEEE 802.3 Clause 14 numbers used (section numbers quoted from memory, see docs/ethernet.md):
bit cell 100 ns (6 clks), Manchester mid-bit transition, TP_IDL positive for at least
250 ns after the last bit, normal link pulse 16 ms +-8 ms, 100 ns wide.
"""
import os
import shutil
import struct
import subprocess
import zlib

import pytest

from fw_helpers import Bench, build
from polyglot.firmware import ethernet_tx_words
from polyglot.refdec import level

scapy = pytest.importorskip("scapy.all")

CLK = 60_000_000
BIT = 6          # clks per 100 ns bit cell
HALF = 3         # clks per half bit
PAYLOAD = b"Hello from Lyrebird"


def make_frame(payload=PAYLOAD) -> bytes:
    pkt = (scapy.Ether(dst="02:00:00:00:00:02", src="02:00:00:00:00:01")
           / scapy.IP(src="192.0.2.1", dst="192.0.2.2", id=0x1234, flags="DF", ttl=64)
           / scapy.UDP(sport=1024, dport=2048)
           / scapy.Raw(payload))
    return bytes(pkt)                       # scapy fills the IP and UDP checksums


def inet_checksum(data: bytes) -> int:
    if len(data) % 2:
        data += b"\0"
    s = sum(struct.unpack(f"!{len(data) // 2}H", data))
    while s >> 16:
        s = (s & 0xFFFF) + (s >> 16)
    return ~s & 0xFFFF


# -- capture ------------------------------------------------------------------
def capture(frames, extra_clks=0, ring=512):
    b = Bench()
    b.add_net("p", lambda b: b.pin(13))
    b.add_net("n", lambda b: b.pin(14))
    b.load(0, build("ethernet_tx.pasm"), tx_ring=(0, ring))
    for f in frames:
        b.host.tx_push(0, ethernet_tx_words(f))
    t0 = b.host.cycle
    b.host.start(1)
    b.run(sum((len(f) + 24) * 48 + 700 for f in frames) + extra_clks)
    assert not b.chip.wr_err
    p, n = b.rec.changes["p"], b.rec.changes["n"]
    times = sorted({t for t, _ in p + n} | {0})
    # level: 0 = zero volts, 1 = +V, 2 = -V, 3 = both driven (illegal, asserted absent)
    trace = [(t, level(p, t) | level(n, t) << 1) for t in times]
    assert all(v != 3 for _, v in trace), "both line drivers on at once"
    return b, trace


# -- independent edge-based decoder -------------------------------------------
def decode_frames(trace):
    """-> list of dicts(start, bits_end, data, edges, tpidl_clks, tpidl_level).

    Frames are runs of non-zero line level. Manchester: every cell has a transition
    at its middle, and the direction is the bit (-V to +V = 1). We find the cell grid
    from the first edge (frame start = first non-zero, which is the start of the first
    cell) and require every mid-cell edge to sit exactly HALF clks into its cell.
    """
    frames = []
    i = 0
    while i < len(trace):
        t, v = trace[i]
        prev = trace[i - 1][1] if i else 0
        if v != 0 and prev == 0:
            j = i
            while j < len(trace) and trace[j][1] != 0:
                j += 1
            end0 = trace[j][0] if j < len(trace) else None      # line goes to zero
            assert end0 is not None, "frame never ends"
            edges = [(tt, vv) for tt, vv in trace[i:j]]          # edges inside the frame
            frames.append(_decode_run(t, end0, edges))
            i = j
        i += 1
    return frames


def _decode_run(start, end0, edges):
    # value held in each interval
    def val(tc):
        v = None
        for tt, vv in edges:
            if tt <= tc:
                v = vv
        return v
    bits, mids = [], []
    k = 0
    while True:
        cell = start + k * BIT
        mid = cell + HALF
        if mid >= end0:
            break
        a, b2 = val(mid - 1), val(mid)
        if {a, b2} != {1, 2}:
            break                      # first cell without a mid-bit transition = TP_IDL
        # the transition edge must be an edge in the trace exactly at mid
        assert (mid, b2) in edges, f"cell {k}: edge not at mid-cell"
        bits.append(1 if b2 == 1 else 0)
        mids.append(mid)
        k += 1
    nbits = len(bits)
    assert nbits % 8 == 0
    data = bytes(sum(bits[8 * i + j] << j for j in range(8)) for i in range(nbits // 8))
    bit_end = start + nbits * BIT
    # no edge may exist except mid-cell edges and cell-boundary edges (bit repeats)
    for tt, _ in edges[1:]:
        r = (tt - start) % BIT
        assert r in (0, HALF), f"edge at {tt} is {r} clks into a cell"
    return dict(start=start, bit_end=bit_end, data=data, nbits=nbits,
                tpidl_clks=end0 - bit_end, tpidl_level=val(bit_end),
                end_zero=end0)


@pytest.fixture(scope="module")
def one_frame():
    frame = make_frame()
    assert len(frame) == 61
    b, trace = capture([frame])
    frames = decode_frames(trace)
    return frame, b, trace, frames


def test_frame_bits_fcs_and_framing(one_frame):
    frame, b, trace, frames = one_frame
    assert len(frames) == 1
    f = frames[0]
    assert f["data"][:7] == b"\x55" * 7                 # preamble
    assert f["data"][7] == 0xD5                         # SFD
    mac = f["data"][8:-4]
    fcs = f["data"][-4:]
    assert mac == frame                                 # untouched, 61 bytes, no padding needed
    assert struct.unpack("<I", fcs)[0] == zlib.crc32(mac)   # on-chip CRC32 bank == zlib
    assert f["nbits"] == (8 + 61 + 4) * 8


def sample_decode(trace, start, nbits):
    """Second, structurally different decoder: no edge search at all. Sample the line
    at 1/4 and 3/4 of every 100 ns cell on the grid anchored at the frame start; a 1 is
    -V then +V. (Same author as the edge decoder, so only a cross-check.)"""
    bits = []
    for k in range(nbits):
        a = level(trace, start + k * BIT + 1)       # 1.5 clks = 1/4 cell, rounded down
        b = level(trace, start + k * BIT + 4)       # 4.5 clks = 3/4 cell, rounded down
        assert {a, b} == {1, 2}
        bits.append(1 if (a, b) == (2, 1) else 0)
    return bytes(sum(bits[8 * i + j] << j for j in range(8)) for i in range(nbits // 8))


def test_sampling_decoder_agrees(one_frame):
    frame, b, trace, frames = one_frame
    f = frames[0]
    assert sample_decode(trace, f["start"], f["nbits"]) == f["data"]


def test_timing_on_the_trace(one_frame):
    frame, b, trace, frames = one_frame
    f = frames[0]
    # half-bit 3 clks: every edge is at 0 or 3 clks into a 6 clk cell (asserted while decoding);
    # check the widths directly as well: no pulse is shorter than 3 clks or longer than 6.
    widths = [t2 - t1 for (t1, _), (t2, _) in zip(trace, trace[1:]) if f["start"] <= t1 < f["bit_end"]]
    assert set(widths) <= {3, 6}, set(widths)
    assert 3 in widths
    # 10 Mb/s: 100 ns per bit
    assert (f["bit_end"] - f["start"]) * 1e9 / CLK == pytest.approx(f["nbits"] * 100.0)
    # preamble: 56 bits of 1010... first half-bit of 0x55 LSB first = bit 1 -> -V then +V
    assert trace[[t for t, _ in trace].index(f["start"])][1] == 2   # starts at -V
    # TP_IDL: positive level held at least 250 ns after the last bit cell, then zero
    assert f["tpidl_level"] == 1
    tp_ns = f["tpidl_clks"] * 1e9 / CLK
    # nominal 350 ns: >= 100 ns above the 250 ns minimum (clock tolerance is 0.035 ns at
    # 100 ppm, so the margin is for slew and driver delay), inside the 2.5-4.5 BT range
    assert 300.0 <= tp_ns <= 450.0, tp_ns
    assert f["tpidl_clks"] == 21
    # after the end pulse the line stays at zero volts
    assert level([(t, v) for t, v in trace], f["end_zero"] + 1) == 0


def test_back_to_back_frames_gap_and_lengths():
    frames = [make_frame(bytes(range(n))) for n in (0, 1, 2, 3, 4, 19)]
    b, trace = capture(frames, ring=512)
    got = decode_frames(trace)
    assert len(got) == len(frames)
    prev_end = None
    for f, fr in zip(got, frames):
        padded = fr.ljust(60, b"\0")
        assert f["data"] == b"\x55" * 7 + b"\xd5" + padded + struct.pack("<I", zlib.crc32(padded))
        assert f["tpidl_level"] == 1 and 300 <= f["tpidl_clks"] * 1e9 / CLK <= 450
        if prev_end is not None:
            assert (f["start"] - prev_end) >= 96 * BIT      # IFG 9.6 us measured from end of frame
        prev_end = f["bit_end"]


def test_pcap_scapy_and_tshark(one_frame, tmp_path):
    frame, b, trace, frames = one_frame
    mac = frames[0]["data"][8:-4]
    path = tmp_path / "lyrebird-udp.pcap"
    pkts = scapy.Ether(mac)
    scapy.wrpcap(str(path), [pkts], linktype=1)
    out = os.environ.get("ETH_PCAP_OUT")
    if out:
        shutil.copy(path, out)
    pkt, = scapy.rdpcap(str(path))
    assert pkt[scapy.Ether].dst == "02:00:00:00:00:02" and pkt[scapy.Ether].src == "02:00:00:00:00:01"
    ip = bytes(pkt[scapy.IP])[:20]
    # IPv4 header checksum: the one's-complement sum of the whole header must be 0xFFFF
    assert inet_checksum(ip) == 0
    # UDP checksum with the pseudo header, computed here and not by scapy
    udp = bytes(pkt[scapy.UDP])
    pseudo = bytes([192, 0, 2, 1, 192, 0, 2, 2, 0, 17]) + struct.pack("!H", len(udp))
    assert pkt[scapy.UDP].chksum != 0
    assert inet_checksum(pseudo + udp) == 0
    assert (pkt[scapy.UDP].sport, pkt[scapy.UDP].dport) == (1024, 2048)
    assert bytes(pkt[scapy.UDP].payload) == PAYLOAD
    # scapy re-dissection with checksums recomputed gives the same bytes
    again = scapy.Ether(bytes(pkt))
    del again[scapy.IP].chksum
    del again[scapy.UDP].chksum
    assert bytes(again) == mac
    exe = os.environ.get("TSHARK") or shutil.which("tshark")
    if not exe:
        pytest.skip("tshark not installed (scapy and the hand-written checksums passed)")
    r = subprocess.run([exe, "-r", str(path), "-o", "ip.check_checksum:TRUE",
                        "-o", "udp.check_checksum:TRUE", "-T", "fields", "-e", "ip.checksum.status",
                        "-e", "udp.checksum.status", "-e", "data.data"],
                       capture_output=True, text=True, check=True)
    st_ip, st_udp, data = r.stdout.strip().split("\t")
    assert st_ip == "1" and st_udp == "1"      # 1 = good (verified, not just present)
    assert bytes.fromhex(data.replace(":", "")) == PAYLOAD


@pytest.mark.slow
def test_normal_link_pulses_timing():
    """NLP: 16 ms +-8 ms apart (Clause 14 link integrity), 100 ns wide, positive polarity."""
    b = Bench()
    b.add_net("p", lambda b: b.pin(13))
    b.add_net("n", lambda b: b.pin(14))
    b.load(0, build("ethernet_tx.pasm"), tx_ring=(0, 16))
    t0 = b.host.cycle
    b.host.start(1)
    b.run(round(CLK * 0.036))
    p, n = b.rec.changes["p"], b.rec.changes["n"]
    rises = [t for t, v in p if v == 1 and t > t0]
    falls = [t for t, v in p if v == 0 and t > t0]
    assert len(rises) >= 2, rises
    assert not [t for t, v in n if v == 1 and t > t0 + 10]      # pulses are positive only
    for r in rises:
        f = next(x for x in falls if x > r)
        assert (f - r) * 1e9 / CLK == pytest.approx(100.0)       # 6 clks = 100 ns
    for a, c in zip(rises, rises[1:]):
        ms = (c - a) / CLK * 1e3
        assert 8.0 <= ms <= 24.0, ms
    print("NLP interval ms:", [(c - a) / CLK * 1e3 for a, c in zip(rises, rises[1:])])
