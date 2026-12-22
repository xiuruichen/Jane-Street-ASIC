"""ISO/IEC 14443-2 type A reader to card modified Miller transmitter (``miller_pcd_tx.pasm``), decoded by sigrok-cli ``miller``.

The Miller encoder in this file is written from the type A description (sequences X, Y and Z) and gives the exact tick of every
pause start; the trace of the firmware must match it, the pauses must be 2 to 3 us wide, and the sigrok decoder must recover the bits."""
import random

import pytest

from fw_helpers import Bench, build, fw_source
from fw_models import first_change, sigrok_run
from lyrebird.asm import assemble
from lyrebird.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
CLK = 60_000_000
TICK = CLK / (105_937 * 16)                 # 35.39 clks


def byte_bits(v, parity=True):
    d = [v >> i & 1 for i in range(8)]
    return d + ([1 - sum(d) % 2] if parity else [])          # odd parity


def frame(bytes_, short=False):
    if short:
        return [bytes_[0] >> i & 1 for i in range(7)]
    out = []
    for b in bytes_:
        out += byte_bits(b)
    return out


def words(bits):
    return [2 << 30] + [b << 30 for b in bits] + [3 << 30]


def run(frames, source=None):
    prog = build("miller_pcd_tx.pasm") if source is None else assemble(source)
    b = Bench()
    b.add_net("rf", lambda b: b.pin(14))
    b.load(0, prog, tx_ring=(0, 256))
    for f in frames:
        b.host.tx_push(0, words(f + [0]))       # the host sends the closing 0 itself
    b.host.start(1)
    cells = sum(len(f) + 1 + 1 + 8 for f in frames)
    b.run(int(60_000 + cells * 16 * TICK + 20_000 * 16))
    return b


def encode(bits):
    """Pause start ticks of one frame relative to the SOF pause: SOF = Z, 1 = X (middle), 0 = Z after 0 or SOF, Y after 1."""
    edges, prev = [0], 0
    for k, bit in enumerate(bits, start=1):
        if bit:
            edges.append(16 * k + 8)
            prev = 1
        else:
            if prev == 0:
                edges.append(16 * k)
            prev = 0
    return edges


def falls_and_rises(b):
    ch = [(c, v) for c, v in b.rec.changes["rf"] if c > 100]
    return [c for c, v in ch if v == 0], [c for c, v in ch if v == 1]


FRAMES = {
    "REQA": ([0x26], True),
    "WUPA": ([0x52], True),
    "anticollision": ([0x93, 0x20], False),
    "select": ([0x93, 0x70, 0x88, 0x04, 0x12, 0x34, 0x00, 0xAB], False),
    "all ones": ([0xFF, 0xFF], False),
    "all zeros": ([0x00, 0x00, 0x00], False),
}


@pytest.mark.parametrize("name", list(FRAMES))
def test_pause_times_match_the_miller_encoder(name):
    bytes_, short = FRAMES[name]
    bits = frame(bytes_, short) + [0]
    b = run([frame(bytes_, short)])
    falls, rises = falls_and_rises(b)
    exp = encode(bits)
    got = [(c - falls[0]) / TICK for c in falls[:len(exp)]]
    assert len(falls) >= len(exp)
    for g, e in zip(got, exp):
        assert abs(g - e) < 0.5, (got, exp)
    # nothing after the last cell of the frame except the next SOF (none here)
    assert len(falls) == len(exp), (len(falls), len(exp))


def test_pauses_are_two_to_three_microseconds_wide():
    b = run([frame([0x93, 0x70], False)])
    ch = [(c, v) for c, v in b.rec.changes["rf"] if c > 100]
    widths = [(y[0] - x[0]) / CLK * 1e6 for x, y in zip(ch, ch[1:]) if x[1] == 0]
    assert widths and all(2.0 <= w <= 3.0 for w in widths), widths


def test_two_frames_each_start_with_a_sof_pause():
    f1, f2 = frame([0x26], True), frame([0x52], True)
    b = run([f1, f2])
    falls, _ = falls_and_rises(b)
    n1 = len(encode(f1 + [0]))
    gap = (falls[n1] - falls[n1 - 1]) / TICK
    assert gap > 64, gap                                  # at least four bit cells of idle carrier
    e2 = encode(f2 + [0])
    got2 = [(c - falls[n1]) / TICK for c in falls[n1:n1 + len(e2)]]
    assert all(abs(g - e) < 0.5 for g, e in zip(got2, e2))


@needs_sigrok
@pytest.mark.parametrize("name", list(FRAMES))
def test_sigrok_miller_decodes_the_bits(tmp_path, name):
    bytes_, short = FRAMES[name]
    bits = frame(bytes_, short)
    b = run([bits])
    start = first_change(b.rec, "rf", 0) - 2000
    out = sigrok_run(tmp_path, b, ["rf"], "miller:data=rf:baudrate=105937:edge=falling", "miller=bitstring",
                     start=start, f_clk=CLK, real=True, downsample=1)
    txt = [t.replace(" ", "") for d, t in out]
    want = "0" + "".join(map(str, bits))                 # the decoder counts the SOF as a first 0
    assert any(t.startswith(want) for t in txt), (want, txt)
    assert not any("ERROR" in t for t in txt), txt


FAULTS = {
    "a 1 pauses at the start of the cell": ("    nop side 1 [5]\n    nop side 0 [3]                  ; the pause, t11 to t14",
                                            "    nop side 0 [3]\n    nop side 1 [5]                  ; the pause, t11 to t14"),
    "0 after a 1 also pauses": ("    jmp !x zz side 1                ; t2: after a 0 or the SOF: sequence Z", "    jmp zz side 1                   ; t2: after a 0 or the SOF: sequence Z"),
    "0 after a 0 has no pause": ("zz:\n    nop side 0 [3]", "zz:\n    nop side 1 [3]"),
    "pause 6 ticks wide": ("    nop side 0 [3]                  ; the pause, t11 to t14\n    jmp cell side 1                 ; t15",
                           "    nop side 0 [5]                  ; the pause, t11 to t14\n    jmp cell side 1                 ; t15"),
    "SOF cell one tick short": ("    nop side 1 [6]                  ; t12 to t18", "    nop side 1 [5]                  ; t12 to t18"),
    "bit order reversed": ("    out_shift_right=0", "    out_shift_right=1"),
}


def scenario_ok(source):
    bits = frame([0x93, 0x20, 0xC5], False) + [0]
    try:
        b = run([bits[:-1]], source=source)
    except Exception:
        return False
    falls, _ = falls_and_rises(b)
    exp = encode(bits)
    if len(falls) != len(exp):
        return False
    return all(abs((c - falls[0]) / TICK - e) < 0.5 for c, e in zip(falls, exp))


def test_good_firmware_passes_the_fault_scenario():
    assert scenario_ok(fw_source("miller_pcd_tx.pasm"))


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new = FAULTS[name]
    src = fw_source("miller_pcd_tx.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    assert not scenario_ok(bad), name
