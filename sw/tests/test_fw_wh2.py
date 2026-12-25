"""Fine Offset WH2 frame (``wh2_tx.pasm``): pin-level check against an independent encoder, and decode by rtl_433.

The run uses a 1 MHz pretend clock (``FCLK 1000000``: a 20 us tick is exactly 20 clks), so one clk is one microsecond and
widths are read in us directly. The real program at 60 MHz has a divider of 1200 clks (asserted below). The expected widths
are the ones that rtl_433 publishes for this sensor, not measurements of the program.
rtl_433 is found by the ``RTL433`` environment variable or on PATH; without it the oracle tests skip, and with
``LYREBIRD_REQUIRE_ORACLES=1`` they fail."""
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
MARK = {1: 544, 0: 1524}
SPACE = 1036
RESET_US = 1200             # rtl_433 ends a frame at a space longer than this
PAYLOADS = [
    (0x4B, 0x12, 0x34, 0x56),   # id 177, 56.4 C, 86 %
    (0x43, 0x00, 0xF6, 0x3C),   # id 48, 24.6 C, 60 %
    (0x47, 0x60, 0xD7, 0x51),   # id 118, 21.5 C, 81 %
]
SRC = Path(__file__).resolve().parents[1] / "firmware" / "wh2_tx.pasm"


def crc8(data) -> int:
    """CRC-8, poly 0x31, init 0, MSB first, no reflection (rtl_433 crc8)."""
    c = 0
    for byte in data:
        c ^= byte
        for _ in range(8):
            c = ((c << 1) ^ 0x31) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return c


def expected_pairs(payloads):
    """Independent encoder: (mark_us, space_us) per bit, frames back to back. None = the space that ends a frame."""
    pairs = []
    for p in payloads:
        bits = [1] * 8 + [(byte >> (7 - i)) & 1 for byte in p for i in range(8)]
        bits += [(crc8(p) >> (7 - i)) & 1 for i in range(8)]
        for k, bit in enumerate(bits):
            pairs.append((MARK[bit], None if k == len(bits) - 1 else SPACE))
    return pairs


def word(p):
    return (p[0] << 24) | (p[1] << 16) | (p[2] << 8) | p[3]


def program(source=None):
    if source is None:
        return build("wh2_tx.pasm", FCLK=PRETEND_FCLK)
    assert ".define FCLK 60000000" in source
    return assemble(source.replace(".define FCLK 60000000", f".define FCLK {PRETEND_FCLK}"))


def run_pair(payloads, source=None):
    b = Bench()
    b.add_net("rf", lambda b: b.pin(14))
    b.load(0, program(source), tx_ring=(0, 16))
    b.host.tx_push(0, [word(p) for p in payloads])
    b.host.start(1)
    b.run(len(payloads) * 100_000 + 10_000)
    return b


def measured_pairs(b):
    """(mark_us, space_us) per bit from the first rising edge on. The space of the final bit is not closed in the
    trace (the run ends in the idle low), so it is None."""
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
def cached(key, payloads, faults=()):
    src = None
    if faults:
        src = SRC.read_text()
        for old, new in FAULTS[faults[0]]:
            assert src.count(old) == 1, (faults[0], old)
            src = src.replace(old, new)
    b = run_pair(list(payloads), src)
    return measured_pairs(b)


def pin_ok(got, exp):
    """Every mark and space against the published widths; a space of None is a frame end, which must pass the reset gap."""
    if len(got) != len(exp):
        return False
    for (gm, gs), (em, es) in zip(got, exp):
        if abs(gm - em) > TOL_US:
            return False
        if gs is not None and (gs <= RESET_US if es is None else abs(gs - es) > TOL_US):
            return False
    return True


@pytest.fixture(scope="session")
def rtl433():
    exe = os.environ.get("RTL433") or shutil.which("rtl_433")
    if not exe:
        if os.environ.get("LYREBIRD_REQUIRE_ORACLES") == "1":
            pytest.fail("rtl_433 missing (set RTL433 or put rtl_433 on PATH)")
        pytest.skip("rtl_433 missing (set RTL433 or put rtl_433 on PATH)")
    return exe


def decode(exe, pairs, tmp_path):
    f = tmp_path / "wh2.ook"
    lines = [";ook 1 pulses", ";samplerate 250000"] + [f"{m} {s or 4000}" for m, s in pairs] + [";end"]
    f.write_text("\n".join(lines) + "\n")
    out = subprocess.run([exe, "-r", str(f), "-R", "18", "-F", "json"], capture_output=True, text=True, timeout=120)
    return [json.loads(x) for x in out.stdout.splitlines() if x.startswith("{")]


def expected_fields(p):
    return {"model": "Fineoffset-WH2", "id": ((p[0] & 0x0F) << 4) | (p[1] >> 4),
            "temperature_C": (((p[1] & 0x0F) << 8) | p[2]) / 10, "humidity": p[3], "mic": "CRC"}


# ---- planted faults: (old, new) replacements of wh2_tx.pasm text, each must be rejected ----
FAULTS = {
    "CRC-16 polynomial": [("crc_a=CRC8_MAXIM", "crc_a=CRC16_USB")],
    "CRC never fed": [("    crc enable\n", "")],
    "bit order swapped (LSB first)": [("out_shift_right=0", "out_shift_right=1")],
    "mark of a 1 is 340 us too long": [("    jmp space\n", "    nop [16]\n    jmp space\n")],
    "one check bit missing": [("    out null, 24 [10]", "    out null, 25 [10]")],
}


def test_real_divider_is_a_20_us_tick():
    assert ticks_clks(build("wh2_tx.pasm")) == 1200


@pytest.mark.parametrize("p", PAYLOADS)
def test_pin_widths_match_independent_encoder(p):
    got = measured_pairs(run_pair([p, p]))
    assert pin_ok(got, expected_pairs([p, p])), got[:12]


@pytest.mark.parametrize("p", PAYLOADS)
def test_rtl433_decodes_every_field(rtl433, tmp_path, p):
    pairs = cached("ok", (p, p))
    recs = decode(rtl433, pairs, tmp_path)
    assert len(recs) == 2, recs                                      # both frames
    exp = expected_fields(p)
    for r in recs:
        assert r["model"] == exp["model"]
        assert r["id"] == exp["id"]
        assert abs(r["temperature_C"] - exp["temperature_C"]) < 0.05
        assert r["humidity"] == exp["humidity"]
        assert r["mic"] == exp["mic"]


@pytest.mark.parametrize("fault", sorted(FAULTS))
def test_fault_fails_pin_check(fault):
    p = PAYLOADS[0]
    got = cached("f", (p, p), (fault,))
    assert not pin_ok(got, expected_pairs([p, p])), fault


@pytest.mark.parametrize("fault", sorted(FAULTS))
def test_fault_rejected_by_rtl433(rtl433, tmp_path, fault):
    p = PAYLOADS[0]
    recs = decode(rtl433, cached("f", (p, p), (fault,)), tmp_path)
    assert not recs, (fault, recs)


def test_a_flipped_check_bit_is_rejected_by_rtl433(rtl433, tmp_path):
    p = PAYLOADS[0]
    pairs = list(cached("ok", (p, p)))
    for last in (47, 95):
        mark, space = pairs[last]
        pairs[last] = (MARK[0] if mark < 1000 else MARK[1], space)
    assert not decode(rtl433, pairs, tmp_path)
