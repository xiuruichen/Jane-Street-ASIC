"""POCSAG paging transmitter firmware (``pocsag_tx.pasm``), checked two ways.

Oracle 1 (third party): multimon-ng's ``POCSAG1200`` demodulator, fed with the square wave of the pin trace at 22050 Hz.
It must print the expected address, function and numeric message. Skipped when multimon-ng is not found, unless
LYREBIRD_REQUIRE_ORACLES=1 (then missing it is a failure). Find it with LYREBIRD_MULTIMON or on PATH.

Oracle 2 (own, written from ITU-R M.584-2 section 1.4 in this file, sharing no code with the firmware or the CRC
unit): a bit-level deframer that finds the sync codeword, checks each codeword's BCH remainder and even parity, and
decodes the address and numeric message fields. It always runs.

Clock: a 120 kHz pretend clock gives an exact divider of 100 clks per bit (1200 baud). The real program divider is
50000 clks at 60 MHz, asserted on the assembled program. The CRC bank that makes the check bits is loaded by this test
(the .config names a placeholder preset): width 10, poly 0x769 = g, init 0, no reflection. Parity is host-supplied."""
import bisect
import dataclasses
import os
import re
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

from fw_helpers import Bench, build, fw_source, ticks_clks
from lyrebird.asm import assemble
from lyrebird.crc import CrcConfig

FCLK = 120_000
BCH_G = 0x769                                   # x^10+x^9+x^8+x^6+x^5+x^3+1 (M.584-2 section 1.4)
SYNC = 0x7CD215D8
IDLE = 0x7A89C197                               # valid address codeword (section 1.3.4)
PREAMBLE_WORD = 0xAAAAAAAA
BANK_A = CrcConfig(10, BCH_G, 0, False, False, 0, 0)  # plain g: the check bits; parity is host-supplied
BAD_BANK = CrcConfig(11, 0x1BB, 0, False, False, 0, 0)  # (x+1)*g in one bank: rejected design
RUN_CLKS = 140_000
MULTIMON = os.environ.get("LYREBIRD_MULTIMON") or shutil.which("multimon-ng")
REQUIRE = os.environ.get("LYREBIRD_REQUIRE_ORACLES") == "1"


def oracle_or_skip():
    if MULTIMON:
        return
    if REQUIRE:
        pytest.fail("LYREBIRD_REQUIRE_ORACLES=1 but multimon-ng is missing")
    pytest.skip("multimon-ng missing (set LYREBIRD_MULTIMON)")


# -- own reference encoder and deframer (no code shared with the firmware) ---------------------------------
def bch_codeword(info21: int) -> int:
    """Polynomial long division: check bits are the remainder of info * x^10 mod g; bit 32 is even parity."""
    r = info21 << 10
    for i in range(30, 9, -1):
        if r >> i & 1:
            r ^= BCH_G << (i - 10)
    cw31 = (info21 << 10) | (r & 0x3FF)
    return (cw31 << 1) | (bin(cw31).count("1") & 1)


def address_info(identity: int, function: int) -> int:
    """21-bit info of an address codeword: flag 0, the high 18 identity bits, function. Frame = identity & 7."""
    return ((identity >> 3) << 2) | function


def rev4(d: int) -> int:
    return int(format(d, "04b")[::-1], 2)


def numeric_info(digits) -> int:
    """21-bit info of a numeric message codeword: flag 1, five BCD digits, first digit highest. Each digit's four
    bits go on the wire bit No. 1 first (M.584-2 section 2.1), which is the digit's LSB first: rev4 per digit."""
    v = 0
    for d in digits:
        v = (v << 4) | rev4(d)
    return (1 << 20) | v


def deframe(bits: str):
    """Own deframer: codewords after the sync. Returns (flag, info21, ok) for each full codeword."""
    out = []
    for j in range(0, len(bits) - 31, 32):
        w = int(bits[j:j + 32], 2)
        cw31 = w >> 1
        r = cw31
        for i in range(30, 9, -1):
            if r >> i & 1:
                r ^= BCH_G << (i - 10)
        ok = r == 0 and bin(w).count("1") % 2 == 0
        out.append((w >> 31 & 1, (w >> 11) & 0x1FFFFF, ok))
    return out


def decode_batch(bits: str):
    """Return (identity, function, digits) tuples for the address codewords and their numeric messages."""
    at = bits.find(format(SYNC, "032b"))
    assert at >= 0, "no sync codeword"
    cws = deframe(bits[at + 32:at + 32 + 32 * 16])
    res = []
    slot = 0
    while slot < len(cws):
        flag, info, ok = cws[slot]
        if ok and flag == 0 and info != (IDLE >> 11):
            identity = ((info >> 2) << 3) | (slot // 2 & 7)
            func = info & 3
            digits = []
            if slot + 1 < len(cws) and cws[slot + 1][0] == 1 and cws[slot + 1][2] and func == 0:
                m = cws[slot + 1][1] & 0xFFFFF
                digits = [rev4((m >> s) & 0xF) for s in (16, 12, 8, 4, 0)]
            res.append((identity, func, digits, all(c[2] for c in cws[slot:slot + 2])))
        slot += 1
    return res, cws


# -- batches and the bench ---------------------------------------------------------------------------------
SCENARIO = [  # (identity, function, digits) -- one address per frame, asymmetric identities and digits
    (0x0ABCD1, 0, [1, 2, 3, 4, 5]),
    (0x13C5A6, 0, [0, 7, 3, 9, 1]),
    (0x1F0E0D, 2, None),
]


def batch_infos(entries):
    """16 codeword slots: address in slot 2*frame, its numeric message in the next slot, idle elsewhere."""
    slots = [IDLE >> 11] * 16
    for identity, func, digits in entries:
        s = 2 * (identity & 7)
        slots[s] = address_info(identity, func)
        if digits is not None:
            slots[s + 1] = numeric_info(digits)
    return slots


def tx_words(slots):
    raw = [PREAMBLE_WORD] * 18 + [SYNC]          # 576 bits of preamble, then the sync codeword
    return [len(raw) - 1] + raw + [len(slots) - 1] + [(s << 11) | ((bch_codeword(s) & 1) << 10) for s in slots]


def run(source=None, crc=BANK_A, clks=RUN_CLKS, slots=None):
    slots = batch_infos(SCENARIO) if slots is None else slots
    if source is None:
        prog = build("pocsag_tx.pasm", FCLK=FCLK)
    else:
        prog = assemble(source.replace("FCLK 60000000", f"FCLK {FCLK}"))
    prog.config = dataclasses.replace(prog.config, crc_a=crc)
    b = Bench()
    b.add_net("tx", lambda b: b.pin(14))
    b.load(0, prog, tx_ring=(0, 64))
    b.host.tx_push(0, tx_words(slots))
    b.host.start(1)
    b.run(clks)
    return b


def bit_string(b, n_bits=None):
    """Sample the pin at the bit grid of the first transition (1 clk resolution, 100 clks per bit)."""
    ch = b.rec.changes["tx"]
    cyc = [c for c, _ in ch]
    grid0 = ch[1][0]
    n = (RUN_CLKS - grid0) // 100 - 1 if n_bits is None else n_bits
    out = []
    for k in range(n):
        i = bisect.bisect_right(cyc, grid0 + k * 100 + 50) - 1
        out.append(str(ch[i][1]))
    return "".join(out)


def expected(entries):
    return sorted((identity, func, digits or []) for identity, func, digits in entries)


def check_decoded(decoded_ok, entries):
    """decoded_ok: list of (identity, func, digits, pair_ok) from decode_batch."""
    got = sorted((i, f, d) for i, f, d, ok in decoded_ok if ok)
    return got == expected(entries)


# -- tests ------------------------------------------------------------------------------------------------
def test_real_divider_is_one_bit_per_tick():
    assert ticks_clks(build("pocsag_tx.pasm")) == 50000


def test_own_codeword_model_is_bch_and_parity_clean():
    # the own reference encoder must produce valid codewords and the standard's idle codeword
    assert bch_codeword(IDLE >> 11) == IDLE
    for info in (0, 1, 0x1FFFFF, 0x0ABCD1, 0x13C5A6):
        cw = bch_codeword(info)
        assert deframe(format(cw, "032b"))[0][2] is True


def test_good_firmware_sends_the_expected_batch():
    b = run()
    bits = bit_string(b)
    decoded, cws = decode_batch(bits)
    assert all(ok for _, _, _, ok in decoded)
    assert check_decoded(decoded, SCENARIO)


def test_sync_and_idle_slots_are_exact():
    b = run()
    bits = bit_string(b)
    at = bits.find(format(SYNC, "032b"))
    assert at > 0
    # the 18 preamble words directly before the sync are alternating bits
    assert bits[at - 576:at] == "10" * 288
    cws = deframe(bits[at + 32:at + 32 + 32 * 16])
    assert [c[1] for c in cws] == batch_infos(SCENARIO)
    assert all(c[2] for c in cws)


def test_bit_timing_is_exact():
    b = run()
    ch = b.rec.changes["tx"]
    widths = {(ch[i + 1][0] - ch[i][0]) for i in range(1, len(ch) - 1)}
    assert widths <= {100, 200, 300, 400, 500, 600}
    assert all(w % 100 == 0 for w in widths)


def test_late_host_push_is_caught_by_bit_timing():
    # sensitivity check for the test above: a word pushed late (FIFO empty) holds the line and the width test fails
    slots = batch_infos(SCENARIO)
    words = tx_words(slots)
    prog = build("pocsag_tx.pasm", FCLK=FCLK)
    prog.config = dataclasses.replace(prog.config, crc_a=BANK_A)
    b = Bench()
    b.add_net("tx", lambda b: b.pin(14))
    b.load(0, prog, tx_ring=(0, 64))
    b.host.tx_push(0, words[:2])
    b.host.start(1)
    b.run(4200)
    b.host.tx_push(0, words[2:])
    b.run(RUN_CLKS - 4200)
    ch = b.rec.changes["tx"]
    widths = {(ch[i + 1][0] - ch[i][0]) for i in range(1, len(ch) - 1)}
    assert not widths <= {100, 200, 300, 400, 500, 600}


@pytest.mark.parametrize("check", ["address", "message"])
def test_multimon_decodes_the_batch(tmp_path, check):
    oracle_or_skip()
    b = run()
    bits = bit_string(b)
    pcm = bytearray()
    n = len(bits) * 22050 // 1200
    for s in range(n):
        pcm += struct.pack("<h", 20000 if bits[s * 1200 // 22050] == "1" else -20000)
    raw = tmp_path / "batch.raw"
    raw.write_bytes(bytes(pcm))
    out = subprocess.run([MULTIMON, "-a", "POCSAG1200", "-t", "raw", str(raw)], capture_output=True, text=True, timeout=120).stdout
    got = re.findall(r"Address:\s+(\d+)\s+Function:\s+(\d)", out)
    got = {(int(a), int(f)) for a, f in got}
    want = {(identity, func) for identity, func, _ in SCENARIO}
    if check == "address":
        assert got == want, out
    else:
        numeric = [re.search(r"Numeric:\s*(\S+)", line) for line in out.splitlines() if "Numeric:" in line]
        texts = {m.group(1) for m in numeric if m}
        assert "12345" in texts and "07391" in texts, out


FAULTS = {
    "no crc reset per codeword": ("    crc reset\n", ""),
    "one bit short of the info": ("    out line, 21\n", "    out line, 20\n"),
    "twice the baud": ("baud=BAUD fclk=FCLK", "baud=2400 fclk=FCLK"),
}


def scenario_ok(source, crc=BANK_A):
    b = run(source=source, crc=crc)
    decoded, _ = decode_batch(bit_string(b))
    return check_decoded(decoded, SCENARIO)


def test_good_firmware_passes_the_fault_scenario():
    assert scenario_ok(fw_source("pocsag_tx.pasm"))


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new = FAULTS[name]
    src = fw_source("pocsag_tx.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    try:
        ok = scenario_ok(bad)
    except Exception:
        ok = False
    assert not ok, name


def test_wrong_bch_generator_in_bank_is_detected():
    # width-11 bank with (x+1)*g: the check bits are wrong
    bad_bank = BAD_BANK
    assert not scenario_ok(fw_source("pocsag_tx.pasm"), crc=bad_bank)
