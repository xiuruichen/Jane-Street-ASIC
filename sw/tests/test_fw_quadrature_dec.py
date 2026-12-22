"""Quadrature decoder firmware (``quadrature_dec.pasm``) at the real 60 MHz clock.

Oracle: an ideal x4 counter in this file. The stimulus is a list of Gray states (clockwise is 0, 1, 3, 2 as B<<1|A) with a time
for each; the expected output is the running position after every valid single-state step (+1 clockwise, -1 counter-clockwise),
a jump over a state is not counted. The firmware words must equal that list exactly."""
import pytest

from fw_helpers import Bench, build, fw_source, stim_device
from lyrebird.asm import assemble

US = 60
FWD = [0, 1, 3, 2]                       # B<<1|A


def stim(steps, step_us=10.0, start_us=50.0):
    """steps: signed counts (+n clockwise, -n counter-clockwise) or the string 'skip' (jump over one state clockwise).
    -> (states list with their times in clks, expected positions)."""
    idx, pos = 0, 0
    states, expect = [(0, FWD[0])], []
    t = start_us * US
    for s in steps:
        if s == "skip":
            idx = (idx + 2) % 4
            t += step_us * US
            states.append((round(t), FWD[idx]))
            continue
        for _ in range(abs(s)):
            idx = (idx + (1 if s > 0 else -1)) % 4
            pos += 1 if s > 0 else -1
            t += step_us * US
            states.append((round(t), FWD[idx]))
            expect.append(pos)
    return states, expect, round(t) + 200 * US


def run(steps, step_us=10.0, source=None, div=None):
    prog = build("quadrature_dec.pasm") if source is None else assemble(source)
    states, expect, end = stim(steps, step_us)
    b = Bench()
    b.ext_ui = 0
    b.load(0, prog, rx_ring=(0, 128))
    b.host.start(1)
    ea = [(c + b.host.cycle, s & 1) for c, s in states]
    eb = [(c + b.host.cycle, s >> 1) for c, s in states]
    b.devices.append(stim_device(ea, 8))
    b.devices.append(stim_device(eb, 9))
    b.run(end + 2000)
    return b, expect, b.drain_rx(0, len(expect) + 3, limit=20000)


SEQ = [12, -5, 9, -20, 3, -3, 8]


def u32(v):
    return v & 0xFFFFFFFF


def test_positions_follow_the_encoder():
    b, expect, got = run(SEQ)
    assert got == [u32(e) for e in expect]


@pytest.mark.parametrize("step_us", [20.0, 10.0, 7.0])
def test_step_rates(step_us):
    b, expect, got = run([15, -15, 4, -9], step_us)
    assert got == [u32(e) for e in expect]


def test_maximum_rate_boundary():
    """A state change every 7 us (143 kHz count rate) is followed; every 1.5 us (the sample period) is not."""
    b, expect, got = run([20, -20], 7.0)
    assert got == [u32(e) for e in expect]
    b, expect, got = run([20, -20], 1.5)
    assert got != [u32(e) for e in expect]


def test_a_skipped_state_is_not_counted():
    b, expect, got = run([5, "skip", 5, -4])
    assert got == [u32(e) for e in expect]


def test_wrap_below_zero_is_twos_complement():
    b, expect, got = run([-3])
    assert got == [0xFFFFFFFF, 0xFFFFFFFE, 0xFFFFFFFD]


FAULTS = {
    "direction swapped": ("    jmp fwd                         ; 0 -> 1\n    jmp bwd                         ; 0 -> 2",
                          "    jmp bwd                         ; 0 -> 1\n    jmp fwd                         ; 0 -> 2"),
    "backward 3->1 counted forward": ("    jmp bwd                         ; 3 -> 1", "    jmp fwd                         ; 3 -> 1"),
    "invalid jump counted": ("    jmp err                         ; 3 -> 0", "    jmp fwd                         ; 3 -> 0"),
    "no resync of the previous state": ("    in pins, 2                      ; the new state becomes the previous one\n", ""),
    "x not signed (counts down as up)": ("    sub x, 1\n", "    add x, 1\n"),
    "one count lost per direction change": ("    add x, 1\n    jmp report", "    add x, 1\n    jmp resync"),
}


def scenario(source):
    b, expect, got = run(SEQ + ["skip", 4, "skip", 4], source=source)
    return got == [u32(e) for e in expect]


def test_good_firmware_passes_the_fault_scenario():
    assert scenario(fw_source("quadrature_dec.pasm"))


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new = FAULTS[name]
    src = fw_source("quadrature_dec.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    try:
        ok = scenario(bad)
    except Exception:
        ok = False
    assert not ok, name
