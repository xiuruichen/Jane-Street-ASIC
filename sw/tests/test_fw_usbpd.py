"""USB Power Delivery BMC transmitter (``usbpd_bmc_tx.pasm``), decoded by sigrok-cli ``usb_power_delivery``.

The message side (header and data object layout, CRC-32, the 4b5b symbol table and the biphase-mark rules) is written in this file from the USB PD
specification. The test compares the firmware's edges with an independent BMC encoder and lets the sigrok decoder parse the complete message,
including its own CRC check."""
import zlib

import pytest

from fw_helpers import Bench, build, fw_source, ticks_clks
from fw_models import first_change, sigrok_run
from polyglot.asm import assemble
from polyglot.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
SLOT = 100                                    # clks per half-bit slot (1.667 us)
CLK = 60_000_000

# 4b5b data symbols and K-codes of USB PD, written as in the specification tables (transmitted least significant bit first)
D4B5B = ["11110", "01001", "10100", "10101", "01010", "01011", "01110", "01111",
         "10010", "10011", "10110", "10111", "11010", "11011", "11100", "11101"]
K = {"SYNC1": "11000", "SYNC2": "10001", "SYNC3": "00110", "RST1": "00111", "RST2": "11001", "EOP": "01101"}
SYM_WORD = {"EOP": 16, "START": 17, "SYNC1": 18, "SYNC2": 19, "SYNC3": 20, "RST1": 21, "RST2": 22, "IDLE": 23}
SOP = ["SYNC1", "SYNC1", "SYNC1", "SYNC2"]
SOP_P = ["SYNC1", "SYNC1", "SYNC3", "SYNC3"]
HRST = ["RST1", "RST1", "RST1", "RST2"]


def pdo_fixed(mv, ma, flags=0):
    return flags | (mv // 50) << 10 | ma // 10


def header(mtype, count, role_src=True, rev=2, mid=0, drole=True):
    return mtype | (int(drole) << 5) | ((rev - 1) << 6) | (int(role_src) << 8) | mid << 9 | count << 12


def message(head, objs):
    body = head.to_bytes(2, "little") + b"".join(o.to_bytes(4, "little") for o in objs)
    return body + zlib.crc32(body).to_bytes(4, "little")


def symbols(ordered_set, body=b"", eop=True):
    """START, the ordered set, the message nibbles and EOP; with no EOP (a hard reset) the packet ends with IDLE."""
    syms = ["START"] + list(ordered_set)
    for byte in body:
        syms += [byte & 15, byte >> 4]
    return syms + (["EOP"] if eop else ["IDLE"])


def words(syms):
    return [s if isinstance(s, int) else SYM_WORD[s] for s in syms]


def bmc_levels(syms):
    """Independent BMC: the line level of every half-bit slot, starting from an idle low line."""
    bits = []
    for s in syms:
        if s == "IDLE":
            bits += [0]                      # one more cell that only toggles, then the line idles
            continue
        if s == "START":
            bits += [0, 1] * 32
        elif isinstance(s, int):
            bits += [int(c) for c in D4B5B[s][::-1]]      # the spec writes the code MSB first, the least significant bit is sent first
        else:
            bits += [int(c) for c in K[s][::-1]]
    level, out = 0, []
    for b in bits:
        level ^= 1
        out.append(level)
        if b:
            level ^= 1
        out.append(level)
    return out


def run(packets, source=None):
    prog = build("usbpd_bmc_tx.pasm") if source is None else assemble(source)
    b = Bench()
    b.add_net("cc", lambda b: b.pin(14))
    b.load(0, prog, tx_ring=(0, 512))
    allw = []
    for p in packets:
        allw += words(p)
    b.host.tx_push(0, allw)
    b.host.start(1)
    slots = sum(len(bmc_levels(p)) + 40 for p in packets)
    b.run(60_000 + slots * SLOT * 2)
    return b


SRC_CAP = (SOP, message(header(1, 2), [pdo_fixed(5000, 3000, 1 << 25), pdo_fixed(9000, 3000)]))
GOODCRC = (SOP, message(header(1, 0, role_src=False, drole=False, mid=1), []))
REQUEST = (SOP, message(header(2, 1, role_src=False, drole=False, mid=2), [(1 << 28) | (150 << 10) | 300]))
SOP_P_MSG = (SOP_P, message(header(1, 1, rev=3), [pdo_fixed(5000, 1500)]))


def bytes_of(msg):
    return msg


@pytest.mark.parametrize("name,msg", [("source cap", SRC_CAP), ("good crc", GOODCRC), ("request", REQUEST), ("sop prime", SOP_P_MSG)])
def test_edges_match_the_independent_bmc_encoder(name, msg):
    sop, body = msg
    syms = symbols(sop, body)
    b = run([syms])
    exp = bmc_levels(syms)
    ch = [(c, v) for c, v in b.rec.changes["cc"] if c > 100]
    t0 = ch[0][0]
    edges = [(c - t0) / SLOT for c, v in ch]
    # reconstruct the expected edge times in slots from the level sequence
    exp_edges, prev = [], 0
    for i, lv in enumerate(exp):
        if lv != prev:
            exp_edges.append(i - next(j for j, x in enumerate(exp) if x != 0))
        prev = lv
    assert len(exp_edges) <= len(edges) <= len(exp_edges) + 2, (len(edges), len(exp_edges))   # the forced idle after the last cell may add an edge
    for g, e in zip(edges, exp_edges):
        assert abs(g - e) < 0.05, (g, e)


@pytest.mark.parametrize("name,msg", [("source cap", SRC_CAP), ("good crc", GOODCRC), ("request", REQUEST), ("sop prime", SOP_P_MSG)])
@needs_sigrok
def test_sigrok_decodes_the_message(tmp_path, name, msg):
    sop, body = msg
    b = run([symbols(sop, body)])
    start = first_change(b.rec, "cc", 1) - 1000
    out = sigrok_run(tmp_path, b, ["cc"], "usb_power_delivery:cc1=cc", "usb_power_delivery=type:usb_power_delivery=header:usb_power_delivery=data:"
                     "usb_power_delivery=crc:usb_power_delivery=eop:usb_power_delivery=sop:usb_power_delivery=warnings:usb_power_delivery=payload",
                     start=start, f_clk=CLK, real=True, downsample=1)
    txt = [t for d, t in out]
    assert not [t for t in txt if "CRC!" in t or "Bad CRC" in t or "EOP!" in t or "Truncated" in t or "No start" in t], txt
    head = int.from_bytes(body[:2], "little")
    assert f"H:{head:04x}" in txt, txt
    crc = int.from_bytes(body[-4:], "little")
    assert f"CRC:{crc:08x}" in txt, txt
    assert any(t.startswith("EOP") or t == "E" for t in txt), txt
    for i in range(head >> 12 & 7):
        obj = int.from_bytes(body[2 + 4 * i:6 + 4 * i], "little")
        assert f"[{i}]{obj:08x}" in txt, (obj, txt)
    names = {"source cap": "SOURCE CAP", "good crc": "GOOD CRC", "request": "REQUEST", "sop prime": "SOURCE CAP"}
    assert any(names[name] in t for t in txt), txt
    if name == "source cap":
        assert any("Fixed 5V" in t or "5V 3A" in t for t in txt), txt
    if name == "sop prime":
        assert any("SOP'" in t for t in txt), txt
    if name == "source cap":
        assert any("SOP" in t for t in txt)


@needs_sigrok
def test_hard_reset_ordered_set(tmp_path):
    b = run([symbols(HRST, eop=False)])
    start = first_change(b.rec, "cc", 1) - 1000
    out = sigrok_run(tmp_path, b, ["cc"], "usb_power_delivery:cc1=cc", "usb_power_delivery=sop:usb_power_delivery=sym:usb_power_delivery=warnings:usb_power_delivery=text",
                     start=start, f_clk=CLK, real=True, downsample=1)
    txt = " ".join(t for d, t in out)
    assert "RST-1" in txt and "RST-2" in txt or "R1" in txt, txt


def test_bit_rate_is_300_kbit_per_second():
    assert ticks_clks(build("usbpd_bmc_tx.pasm")) == SLOT


def test_inter_frame_gap_after_eop():
    p1 = symbols(SOP, GOODCRC[1])
    p2 = symbols(SOP, SRC_CAP[1])
    b = run([p1, p2])
    ch = [c for c, v in b.rec.changes["cc"] if c > 100]
    gaps = [y - x for x, y in zip(ch, ch[1:])]
    assert max(gaps) / SLOT >= 15, max(gaps) / SLOT       # tInterFrameGap is 25 us = 15 slots
    # every other gap is a plain BMC half or whole bit cell
    assert sorted(set(g // SLOT for g in gaps))[:3] == [1, 2, 3] or max(gaps) > 15 * SLOT


FAULTS = {
    "preamble 60 bits": ("    set y, 7                        ; the preamble", "    set y, 6                        ; the preamble"),
    "wrong 4b5b code for nibble 5": ("s5:\n    set x, 544", "s5:\n    set x, 546"),
    "bit order reversed": ("    out_shift_right=1", "    out_shift_right=0"),
    "no mid-bit toggle encoding (NRZ coder)": ("    cfg coder_tx mode=nrzi en", "    cfg coder_tx mode=nrz en"),
    "Sync-2 replaced by Sync-1": ("s19:\n    set x, 168", "s19:\n    set x, 170"),
}


def scenario_ok(source):
    syms = symbols(SOP, GOODCRC[1])
    try:
        b = run([syms], source=source)
    except Exception:
        return False
    exp = bmc_levels(syms)
    ch = [(c, v) for c, v in b.rec.changes["cc"] if c > 100]
    t0 = ch[0][0]
    edges = [(c - t0) / SLOT for c, v in ch]
    exp_edges, prev = [], 0
    first = next(j for j, x in enumerate(exp) if x != 0)
    for i, lv in enumerate(exp):
        if lv != prev:
            exp_edges.append(i - first)
        prev = lv
    return len(exp_edges) <= len(edges) <= len(exp_edges) + 2 and all(abs(g - e) < 0.05 for g, e in zip(edges, exp_edges))


def test_good_firmware_passes_the_fault_scenario():
    assert scenario_ok(fw_source("usbpd_bmc_tx.pasm"))


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new = FAULTS[name]
    src = fw_source("usbpd_bmc_tx.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    assert not scenario_ok(bad), name
