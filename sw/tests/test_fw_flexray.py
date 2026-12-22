"""P12: FlexRay transmit (flexray_tx.pasm), 10 Mbit/s channel A.

Oracles:
  * the expected wire sequence is built in the test from the frame layout (TSS, FSS, BSS "10"
    before each byte, FES, channel idle delimiter). The frame CRC is crccheck Crc24FlexrayA over
    header and payload bytes; the header CRC-11 comes from a bit-serial model in the test. Bits
    are sampled from the TX pin at bit centres, and every edge must sit on a 6-clk bit boundary;
  * the sigrok flexray decoder (independent) must report header CRC OK and frame CRC OK, and
    decode the frame IDs, payload lengths, cycle codes and payload bytes.
Scope: frame encoder only. No slot scheduling, no clock sync, no dynamic segment. The firmware
blocks on each byte (PULL block), so a late host word stretches the bit timing; this is not
measured here.
"""
import dataclasses

import pytest
from crccheck.crc import Crc24FlexrayA

from fw_helpers import Bench, fw_source
from fw_models import sigrok_run
from lyrebird.asm import assemble
from lyrebird.crc import CrcConfig
from lyrebird.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
NAME = "flexray_tx.pasm"
PIN = 14
BAUD = 10_000_000
BIT = 6                                   # clks per bit at 10 Mbit/s and fclk 60 MHz
TSS_BITS = 6                              # dominant bits before FSS (firmware: out line, 6)

CRC24_A = CrcConfig(24, 0x5D6DCB, 0xFEDCBA, False, False, 0, 0)


def bits_msb(v: int, n: int) -> list[int]:
    return [(v >> (n - 1 - i)) & 1 for i in range(n)]


def hcrc11(bits: list[int]) -> int:
    """Bit-serial CRC-11/FLEXRAY model (poly 0x385, init 0x01A, MSB first, no reflection)."""
    reg = 0x01A
    for b in bits:
        fb = ((reg >> 10) & 1) ^ b
        reg = (reg << 1) & 0x7FF
        if fb:
            reg ^= 0x385
    return reg


def frame_bytes(fid: int, cyc: int, flags: tuple, payload: bytes) -> list[int]:
    """The 5 header bytes (40 bits after FSS) followed by the payload bytes."""
    res, ppi, nf, sync, sup = flags
    assert len(payload) % 2 == 0 and fid < 2048 and cyc < 64
    nunits = len(payload) // 2
    head = [res, ppi, nf, sync, sup] + bits_msb(fid, 11) + bits_msb(nunits, 7)   # bitnum 1..23
    hc = hcrc11(head[3:23])                                                       # bitnum 4..23
    bits = head + bits_msb(hc, 11) + bits_msb(cyc, 6)                             # 40 bits
    hdr = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, 40, 8)]
    return hdr + list(payload)


def wire_expected(frames) -> list[int]:
    exp = []
    for fid, cyc, flags, payload in frames:
        data = frame_bytes(fid, cyc, flags, payload)
        crc = Crc24FlexrayA.calc(bytes(data)).to_bytes(3, "big")
        exp += [0] * TSS_BITS + [1]                          # TSS (dominant), FSS (recessive)
        for byte in data + list(crc):
            exp += [1, 0] + bits_msb(byte, 8)                # BSS "10" before every byte
        exp += [0] + [1] * 12                                 # FES low, then high + 11 idle bits
    return exp


def host_words(frames) -> list[int]:
    words = []
    for fid, cyc, flags, payload in frames:
        data = frame_bytes(fid, cyc, flags, payload)
        words += [len(data)] + [b << 24 for b in data]
    return words


def run_src(src: str, frames, mod=None, **defs):
    prog = assemble(src, defines=dict(BAUD=BAUD, **defs))
    prog = dataclasses.replace(prog, config=dataclasses.replace(prog.config, crc_a=CRC24_A, **(mod or {})))
    words = host_words(frames)
    nbits = len(wire_expected(frames))
    b = Bench()
    b.add_net("tx", lambda b: b.pin(PIN))
    b.load(0, prog, tx_ring=(0, 128))
    b.host.tx_push(0, words)
    b.host.start(1)
    b.run(nbits * BIT + 3000)
    return b, prog


def tss_start(b) -> int:
    """Clk of the first dominant edge after the line first goes recessive (the TSS)."""
    up = next(c for c, v in b.rec.changes["tx"] if v == 1)
    return next(c for c, v in b.rec.changes["tx"] if v == 0 and c > up)


def wire_bits(b, n: int) -> tuple[list[int], int]:
    """Sample the TX pin at bit centres from the TSS."""
    t0 = tss_start(b)
    return [b.rec.level_at("tx", t0 + BIT * k + BIT // 2) for k in range(n)], t0


# flags = (reserved, PPI, NF, sync, startup); every combination below is legal
FRAMES = [
    (0x005, 0, (0, 0, 1, 1, 0), bytes(range(16))),                  # sync data frame, 8 words
    (0x7FF, 63, (0, 0, 1, 1, 1), bytes([0xAA, 0x55, 0x00, 0xFF])),  # startup+sync, max ID and cycle
    (0x123, 17, (0, 0, 0, 0, 0), b""),                              # null frame, no payload
    (0x001, 1, (0, 0, 1, 0, 0), bytes([0x12, 0x34, 0x56, 0x78, 0x9A, 0xBC, 0xDE, 0xF0])),  # plain data
]


def test_flexray_wire_bits_match_spec():
    b, prog = run_src(fw_source(NAME), FRAMES)
    exp = wire_expected(FRAMES)
    got, t0 = wire_bits(b, len(exp))
    assert got == exp
    edges = [c for c, v in b.rec.changes["tx"] if c >= t0]
    assert all((c - t0) % BIT == 0 for c in edges)               # every edge on a bit boundary


def test_flexray_bit_period_and_bss_positions():
    b, prog = run_src(fw_source(NAME), FRAMES[:1])
    exp = wire_expected(FRAMES[:1])
    got, t0 = wire_bits(b, len(exp))
    # the first BSS is right after the FSS; the sync frame has 16 payload bytes
    assert got[TSS_BITS + 1:TSS_BITS + 3] == [1, 0]
    assert got[len(exp) - 13] == 0 and got[len(exp) - 12:] == [1] * 12


@needs_sigrok
def test_flexray_sigrok_decodes_header_and_frame_crc(tmp_path):
    b, prog = run_src(fw_source(NAME), FRAMES)
    start = tss_start(b) - 4 * BIT
    out = sigrok_run(tmp_path, b, ["tx"], "flexray:channel=tx",
                     "flexray=header-crc:flexray=frame-crc:flexray=id:flexray=length:flexray=cycle:"
                     "flexray=data-byte", start=start, real=True)
    txt = [t for d, t in out]
    hcrc = [t for t in txt if t.startswith("Header CRC")]
    fcrc = [t for t in txt if t.startswith("Frame CRC")]
    ids = [int(t.split(":")[1]) for t in txt if t.startswith("Frame ID")]
    lens = [int(t.split(":")[1]) for t in txt if t.startswith("Payload length")]
    cycs = [int(t.split(":")[1]) for t in txt if t.startswith("Cycle:")]
    data = [int(t.split("0x")[1], 16) for t in txt if t.startswith("Data byte")]
    assert len(hcrc) == len(FRAMES) and all(t.endswith("(OK)") for t in hcrc), hcrc
    assert len(fcrc) == len(FRAMES) and all(t.endswith("(OK)") for t in fcrc), fcrc
    assert ids == [f[0] for f in FRAMES], ids
    assert lens == [len(f[3]) // 2 for f in FRAMES], lens          # length field counts 16-bit words
    assert cycs == [f[1] for f in FRAMES], cycs
    assert data == [x for f in FRAMES for x in f[3]], data


# Planted faults: each mutant must change the wire (or its bit-period) relative to the spec.
MUTANTS = {
    "bss_swapped": ("set x, 2\n", "set x, 1\n"),                  # BSS 0 then 1
    "bss_in_crc": ("    crc disable                     ; BSS stays out of the CRC; waits for the last byte\n",
                   "    crc enable\n"),                             # BSS bits absorbed by the CRC
    "fes_short": ("out line, 12", "out line, 11"),                  # idle delimiter one bit short
    "crc_not_reset": ("    crc reset\n", ""),                       # CRC carries over between frames
    "baud_5m": ("baud=BAUD fclk=FCLK", "baud=5000000 fclk=FCLK"),   # wrong bit rate
}


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_flexray_planted_faults_detected(name):
    # two frames: a short FES/idle delimiter only shows as an early second TSS
    old, new = MUTANTS[name]
    src = fw_source(NAME)
    assert src.count(old) == 1, f"mutant anchor {name} not unique"
    frames = FRAMES[:2]
    b, prog = run_src(src.replace(old, new), frames)
    exp = wire_expected(frames)
    got, t0 = wire_bits(b, len(exp))
    edges_ok = all((c - t0) % BIT == 0 for c, _ in b.rec.changes["tx"] if c >= t0)
    assert got != exp or not edges_ok, f"fault {name} not detected"
