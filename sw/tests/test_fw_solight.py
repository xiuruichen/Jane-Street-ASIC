"""Solight TE44 frame (``solight_te44_tx.pasm``): pin-level check against an independent encoder, and decode by rtl_433.

Runs on a 1 MHz pretend clock (a 12 us tick is exactly 12 clks). The real program at 60 MHz has a divider of 720 clks
(asserted below). The expected gaps are the ones that rtl_433 publishes for this sensor. rtl_433 is found by the ``RTL433`` environment variable or on PATH; without it the oracle tests skip,
and with ``LYREBIRD_REQUIRE_ORACLES=1`` they fail."""
import json
import os
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

import pytest

from fw_helpers import Bench, build, ticks_clks
from lyrebird.asm import assemble

PRETEND_FCLK = 1_000_000
TOL_US = 4
MARK = 516                  # not published; the decoder reads only the gaps
GAP = {0: 972, 1: 1932}     # PPM: the gap after a mark is the bit
ROW_GAP = 3880              # row separator gap (rtl_433: 3000..6000 us ends a row)
ROWS = 4
END_GAP = 8000              # open final gap for the decoder
# (b0 id, b1 battery|channel|temp high nibble, b2 temp low byte)
PAYLOADS = [
    (0x5A, 0x80, 0xD7),     # id 90, battery ok, channel 1, 21.5 C
    (0xC3, 0x90, 0x3A),     # id 195, battery ok, channel 2, 5.8 C
    (0x21, 0x2F, 0xDD),     # id 33, channel 3, -3.5 C (12-bit two's complement)
]
SRC = Path(__file__).resolve().parents[1] / "firmware" / "solight_te44_tx.pasm"


def crc8_init(data, init):
    """CRC-8, poly 0x31, MSB first, no reflection, given init (rtl_433 crc8)."""
    c = init
    for byte in data:
        c ^= byte
        for _ in range(8):
            c = ((c << 1) ^ 0x31) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return c


def wire_crc(p):
    """Protocol CRC: init 0x6c over b0 b1 b2 and the 1111 0000 nibble pair (rtl_433 solight_te44.c tmp[0..3])."""
    return crc8_init([p[0], p[1], p[2], 0xF0], 0x6c)


def row_bits(p):
    """37 bits sent for one row: 24 data bits, 1111, 8 CRC bits, separator 0."""
    bits = [(v >> (7 - i)) & 1 for v in p for i in range(8)]
    bits += [1, 1, 1, 1]
    bits += [(wire_crc(p) >> (7 - i)) & 1 for i in range(8)]
    bits += [0]
    return bits


def expected_pairs(rows):
    """Independent encoder: (mark_us, gap_us) per bit, then the row separator per row."""
    pairs = []
    for p in rows:
        for bit in row_bits(p):
            pairs.append((MARK, GAP[bit]))
        pairs.append((MARK, ROW_GAP))
    return pairs


def sword(p):
    return (p[0] << 24) | (p[1] << 16) | (p[2] << 8) | 0xF0


def program(source=None):
    if source is None:
        return build("solight_te44_tx.pasm", FCLK=PRETEND_FCLK)
    assert ".define FCLK 60000000" in source
    return assemble(source.replace(".define FCLK 60000000", f".define FCLK {PRETEND_FCLK}"))


def run_rows(p, source=None):
    b = Bench()
    b.add_net("rf", lambda b: b.pin(14))
    b.load(0, program(source), tx_ring=(0, 16))
    b.host.tx_push(0, [sword(p)] * ROWS)
    b.host.start(1)
    b.run(ROWS * 150_000 + 20_000)
    return b


def measured_pairs(b):
    """(mark_us, gap_us) per bit from the first rising edge on. The gap of the final pulse is not closed in the
    trace, so it is None."""
    ch = [(c, v) for c, v in b.rec.changes["rf"]]
    segs = [(v, c2 - c) for (c, v), (c2, _) in zip(ch, ch[1:])]
    start = next(i for i, (v, _) in enumerate(segs) if v == 1)
    segs = segs[start:]
    pairs = []
    for i in range(0, len(segs), 2):
        hv, hd = segs[i]
        assert hv == 1
        if i + 1 < len(segs):
            lv, ld = segs[i + 1]
            assert lv == 0
            pairs.append((hd, ld))
        else:
            pairs.append((hd, None))
    return pairs


@lru_cache(maxsize=None)
def cached(key, p, faults=()):
    src = None
    if faults:
        src = SRC.read_text()
        for old, new in FAULTS[faults[0]]:
            assert src.count(old) == 1, (faults[0], old)
            src = src.replace(old, new)
    return measured_pairs(run_rows(p, src))


def pin_ok(got, exp):
    """Every mark and gap against the published widths. Only the very last gap is open (None)."""
    if len(got) != len(exp):
        return False
    return all(abs(gm - em) <= TOL_US and (gs is None or abs(gs - es) <= TOL_US) for (gm, gs), (em, es) in zip(got, exp))


@pytest.fixture(scope="session")
def rtl433():
    exe = os.environ.get("RTL433") or shutil.which("rtl_433")
    if not exe:
        if os.environ.get("LYREBIRD_REQUIRE_ORACLES") == "1":
            pytest.fail("rtl_433 missing (set RTL433 or put rtl_433 on PATH)")
        pytest.skip("rtl_433 missing (set RTL433 or put rtl_433 on PATH)")
    return exe


def decode(exe, pairs, tmp_path):
    f = tmp_path / "solight.ook"
    lines = [(m, END_GAP if s is None else s) for m, s in pairs]
    f.write_text("\n".join([";ook 1 pulses", ";samplerate 250000"] + [f"{m} {s}" for m, s in lines] + [";end"]) + "\n")
    out = subprocess.run([exe, "-r", str(f), "-R", "85", "-F", "json"], capture_output=True, text=True, timeout=120)
    return [json.loads(x) for x in out.stdout.splitlines() if x.startswith("{")]


def expected_record(p):
    t = ((p[1] & 0x0F) << 8) | p[2]
    if t & 0x800:
        t -= 0x1000
    return {"model": "Solight-TE44", "id": p[0], "channel": ((p[1] >> 4) & 3) + 1,
            "temperature_C": t / 10, "mic": "CRC"}


def rec_ok(r, p):
    e = expected_record(p)
    return (r.get("model") == e["model"] and r.get("id") == e["id"] and r.get("channel") == e["channel"]
            and r.get("mic") == e["mic"] and abs(r.get("temperature_C", 1e9) - e["temperature_C"]) < 0.05)


# ---- planted faults: (old, new) replacements of solight_te44_tx.pasm text, each must be rejected ----
FAULTS = {
    "CRC-16 polynomial": [("crc_a=CRC8_MAXIM", "crc_a=CRC16_USB")],
    "CRC prefix missing": [("    mov osr, y\n", "    mov osr, null\n")],
    "CRC never fed": [("    crc enable\n", "")],
    "bit order swapped (LSB first)": [("out_shift_right=0", "out_shift_right=1")],
    "zero gap too long (reads as 1)": [("zero:\n    set pins, 0 [31]", "zero:\n    set pins, 0 [31]\n    nop [31]\n    nop [31]")],
    "one bit missing in each part": [("pull_thresh=28", "pull_thresh=27")],
}


def test_real_divider_is_a_12_us_tick():
    assert ticks_clks(build("solight_te44_tx.pasm")) == 720


@pytest.mark.parametrize("p", PAYLOADS)
def test_pin_widths_match_independent_encoder(p):
    got = measured_pairs(run_rows(p))
    exp = expected_pairs([p] * ROWS)
    assert pin_ok(got, exp), (got[:4], exp[:4])


@pytest.mark.parametrize("p", PAYLOADS)
def test_rtl433_decodes_every_field(rtl433, tmp_path, p):
    recs = decode(rtl433, cached("ok", p), tmp_path)
    assert any(rec_ok(r, p) for r in recs), recs


@pytest.mark.parametrize("fault", list(FAULTS))
def test_fault_fails_pin_check(fault):
    p = PAYLOADS[0]
    assert not pin_ok(cached("f", p, (fault,)), expected_pairs([p] * ROWS))


@pytest.mark.parametrize("fault", list(FAULTS))
def test_fault_rejected_by_rtl433(rtl433, tmp_path, fault):
    p = PAYLOADS[0]
    recs = decode(rtl433, cached("f", p, (fault,)), tmp_path)
    assert not any(rec_ok(r, p) for r in recs), recs


def test_a_flipped_check_bit_is_rejected_by_rtl433(rtl433, tmp_path):
    p = PAYLOADS[0]
    pairs = list(cached("ok", p))
    for row in range(ROWS):
        i = 38 * row + 35                                              # the last CRC bit
        pairs[i] = (pairs[i][0], GAP[0] if pairs[i][1] > 1452 else GAP[1])
    assert not decode(rtl433, pairs, tmp_path)
