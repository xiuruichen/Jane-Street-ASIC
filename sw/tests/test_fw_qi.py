"""Qi receiver-to-charger communication transmitter (``qi_tx.pasm``), decoded by sigrok-cli ``qi``.

The host side (11 bit frames with odd parity, packet length from the header, XOR checksum) is written in this file from the Qi
communications description and is independent of the firmware. The firmware is the differential bi-phase line encoder. The run
uses a 600 kHz pretend clock (DIV 10 instead of 1000: the same 16.667 us tick), the VCD is written with the same clock so
sigrok sees the real 2 kHz timing. The edge spacing is asserted exactly on the trace."""
import pytest

from fw_helpers import Bench, build, fw_source, ticks_clks
from fw_models import first_change, sigrok_run
from polyglot.asm import assemble
from polyglot.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
FCLK = 600_000
DIVX = 10                          # clks per tick at the pretend clock


def frame(byte):
    """Start 0, data LSB first, odd parity, stop 1; bit 0 of the word is sent first."""
    data = [byte >> i & 1 for i in range(8)]
    par = (1 + sum(data)) & 1
    bits = [0] + data + [par, 1]
    return sum(b << i for i, b in enumerate(bits))


def packet_words(header, msg):
    body = [header] + list(msg)
    chk = 0
    for x in body:
        chk ^= x
    return [0x7FF, 0x7FF] + [frame(x) for x in body + [chk]] + [0]     # a closing frame: sigrok needs one more edge to end the stop bit


def run(words, source=None):
    prog = build("qi_tx.pasm", DIV=DIVX) if source is None else assemble(source.replace("DIV 1000", f"DIV {DIVX}"))
    b = Bench()
    b.add_net("qi", lambda b: b.pin(14))
    b.load(0, prog, tx_ring=(0, 64))
    b.host.tx_push(0, words)
    b.host.start(1)
    b.run(int((len(words) * 11 * 0.0005 + 0.004) * FCLK))
    return b


PACKETS = {
    "signal strength": (0x01, [0x5A]),
    "end power transfer": (0x02, [0x01]),
    "control error": (0x03, [0xFB]),
    "received power": (0x04, [0x37]),
    "identification": (0x71, [0x12, 0x34, 0x56, 0x80, 0xAB, 0xCD, 0xEF]),
}


def test_real_divider_is_one_sixtieth_of_a_half_bit():
    assert ticks_clks(build("qi_tx.pasm")) == 1000


def test_edge_spacing_is_exact_in_ticks():
    b = run(packet_words(0x01, [0x55]))
    ch = [c for c, v in b.rec.changes["qi"] if c > 100]
    gaps = [(y - x) // DIVX for x, y in zip(ch, ch[1:])] 
    assert set(gaps) <= {15, 30}, sorted(set(gaps))        # a half bit (the two edges of a 1) or a whole bit (a 0)
    # eleven ones: 22 half-bit gaps; the whole packet is 3 frames + 22 preamble bits
    assert gaps.count(15) % 2 == 0


@needs_sigrok
@pytest.mark.parametrize("name", list(PACKETS))
def test_sigrok_decodes_the_packet(tmp_path, name):
    header, msg = PACKETS[name]
    b = run(packet_words(header, msg))
    start = first_change(b.rec, "qi", 1) - 30
    out = sigrok_run(tmp_path, b, ["qi"], "qi:qi=qi", "qi=bytes-errors:qi=packets-data:qi=packets-checksum-ok:qi=packets-checksum-err",
                     start=start, f_clk=FCLK, real=True, downsample=1000)
    txt = [t for d, t in out]
    assert "Checksum OK" in txt and "Checksum error" not in txt, txt
    head = txt[: txt.index("Checksum OK")]                       # the closing frame after the packet is not a valid byte
    assert not [t for t in head if t in ("Start error", "Parity error", "Stop error")], txt
    assert any(t.startswith(("Signal Strength: 90", "End Power Transfer: Charge Complete", "Control Error: -5",
                             "Received Power: 55", "Identification: Version = 1.2")) for t in txt), txt


FAULTS = {
    "no mid-bit edge for a 1": ("    xor y, 1                        ; a 1: the mid-bit edge at tick 17\n    nop [2]\n    mov pins, y [11]",
                                "    nop [3]                         ; a 1\n    mov pins, y [11]"),
    "mid-bit edge for a 0 as well": ("zero:\n    nop [16]", "zero:\n    xor y, 1\n    nop [2]\n    mov pins, y [11]"),
    "bit order reversed": ("    out_shift_right=1", "    out_shift_right=0"),
    "bit 7.5 percent long": ("    mov pins, y [9]                 ; bit boundary edge at tick 2", "    mov pins, y [11]                ; bit boundary edge at tick 2"),
    "frame cut to 10 bits": ("pull_thresh=11", "pull_thresh=10"),
}


def scenario_ok(source, tmp_path):
    b = run(packet_words(0x01, [0x5A]), source=source)
    ch = [c for c, v in b.rec.changes["qi"] if c > 100]
    gaps = [(y - x) // DIVX for x, y in zip(ch, ch[1:])]
    # reference: DBP edges of the word sequence, derived in the test (boundary edge always, a mid edge for each 1)
    words = packet_words(0x01, [0x5A])
    edges = []
    t = 2
    for w in words:
        for i in range(11):
            bit = w >> i & 1
            edges.append(t)
            if bit:
                edges.append(t + 15)
            t += 30
    exp_gaps = [y - x for x, y in zip(edges, edges[1:])]
    return gaps[: len(exp_gaps)] == exp_gaps


def test_good_firmware_passes_the_fault_scenario(tmp_path):
    assert scenario_ok(fw_source("qi_tx.pasm"), tmp_path)


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(tmp_path, name):
    old, new = FAULTS[name]
    src = fw_source("qi_tx.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    try:
        ok = scenario_ok(bad, tmp_path)
    except Exception:
        ok = False
    assert not ok, name
