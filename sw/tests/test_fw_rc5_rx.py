"""Philips RC-5 receiver firmware (``ir_rc5_rx.pasm``).

Oracle: the stimulus is built in the test from the RC-5 definition (14 bits, 1.778 ms per bit, Manchester with the
demodulated-receiver polarity: 1 = high then low, 0 = low then high) and is decoded independently by sigrok-cli
``ir_rc5`` (active-low). The firmware words must equal the fields sigrok decodes. One test runs at the real 60 MHz
clock; the scale and fault tests use a 1 MHz pretend clock (the divider scales, the instruction stream is the same)."""
import pytest

from fw_helpers import Bench, build, fw_source, stim_device
from fw_models import first_change, sigrok_run
from lyrebird.asm import assemble
from lyrebird.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
BIT_US = 1778.0


def rc5_word(toggle, addr, cmd, s2=1):
    return 1 << 13 | s2 << 12 | toggle << 11 | addr << 6 | cmd


def wave(words, fclk, start, scale=1.0, gap_us=60_000):
    """Receiver output events (clk, level): idle high, 1 = high then low, 0 = low then high."""
    ev, t, cur = [(0, 1)], float(start), 1
    half = BIT_US / 2 * scale * fclk / 1e6

    def level(v):
        nonlocal t, cur
        if v != cur:
            ev.append((round(t), v))
            cur = v
        t += half

    for w in words:
        for i in range(13, -1, -1):
            bit = w >> i & 1
            level(1 if bit else 0)
            level(0 if bit else 1)
        level(1)
        t += gap_us * fclk / 1e6
    return ev, round(t)


def run(words, fclk, scale=1.0, source=None, gap_us=60_000):
    prog = build("ir_rc5_rx.pasm", FCLK=fclk) if source is None else assemble(source.replace("FCLK 60000000", f"FCLK {fclk}"))
    b = Bench()
    b.ext_ui = 1
    b.add_net("ir", lambda b: b.ext_ui & 1)
    b.load(0, prog, rx_ring=(0, 16))
    b.host.start(1)
    ev, end = wave(words, fclk, b.host.cycle + 2000, scale, gap_us)
    b.devices.append(stim_device(ev, 8))
    b.run(end - b.host.cycle + int(0.005 * fclk))
    return b, b.drain_rx(0, len(words), limit=5000)


WORDS = [rc5_word(0, 5, 35), rc5_word(1, 0, 0), rc5_word(0, 31, 63), rc5_word(1, 21, 17), rc5_word(0, 0, 1)]


@pytest.mark.parametrize("scale", [1.0, 0.88, 1.12])
def test_words_at_scaled_bit_times(scale):
    b, got = run(WORDS, 1_000_000, scale)
    assert got == WORDS


def test_extended_rc5_s2_zero():
    ws = [rc5_word(0, 3, 70 & 63, s2=0), rc5_word(1, 9, 5)]
    b, got = run(ws, 1_000_000)
    assert got == ws


@needs_sigrok
def test_real_clock_frame_matches_sigrok(tmp_path):
    fclk = 60_000_000
    ws = [rc5_word(1, 17, 42)]
    b, got = run(ws, fclk, gap_us=3000)
    start = first_change(b.rec, "ir", 0) - 4
    out = sigrok_run(tmp_path, b, ["ir"], "ir_rc5:ir=ir:polarity=active-low",
                     "ir_rc5=address:ir_rc5=command:ir_rc5=togglebit-0:ir_rc5=togglebit-1", start=start, f_clk=fclk,
                     real=True, downsample=200)
    txt = [t for d, t in out]
    num = lambda pre: [int(t.split(":")[1].split()[0]) for t in txt if t.startswith(pre)]  # noqa: E731
    assert num("Address") == [17] and num("Command") == [42] and num("Togglebit") == [1], txt
    assert got == ws and (got[0] >> 6 & 31, got[0] & 63, got[0] >> 11 & 1) == (17, 42, 1)


@needs_sigrok
def test_scaled_stimulus_is_valid_per_sigrok(tmp_path):
    fclk = 1_000_000
    b, got = run(WORDS[:3], fclk)
    start = first_change(b.rec, "ir", 0) - 4
    out = sigrok_run(tmp_path, b, ["ir"], "ir_rc5:ir=ir:polarity=active-low", "ir_rc5=address:ir_rc5=command",
                     start=start, f_clk=fclk, real=True, downsample=10)
    txt = [t for d, t in out]
    num = lambda pre: [int(t.split(":")[1].split()[0]) for t in txt if t.startswith(pre)]  # noqa: E731
    assert num("Address") == [w >> 6 & 31 for w in got] and num("Command") == [w & 63 for w in got], txt


FAULTS = {
    "sample too late (near the next middle edge)": ("    nop [5]\n    jmp pin one", "    nop [9]\n    jmp pin one"),
    "sample too early (before the boundary edge)": ("    nop [5]\n    jmp pin one", "    nop [1]\n    jmp pin one"),
    "polarity inverted": ("one:\n    wait 0 pin 0                    ; a 1", "one:\n    wait 1 pin 0                    ; a 1"),
    "one bit short": ("    set y, 12 ", "    set y, 11 "),
    "S1 not counted": ("    set x, 1\n    in x, 1                         ; S1 = 1\n", "    set x, 0\n    in x, 1                         ; S1 = 1\n"),
    "first sample late": ("    nop [3]\nbit:", "    nop [13]\nbit:"),
    "S1 middle edge awaited with the wrong polarity": ("    wait 0 pin 0                    ; middle of S1", "    wait 1 pin 0                    ; middle of S1"),
}


def scenario(source):
    ws = [rc5_word(0, 5, 35), rc5_word(1, 31, 63), rc5_word(0, 0, 1), rc5_word(1, 17, 42)]
    b, got = run(ws, 1_000_000, source=source, gap_us=2000)
    return got == ws


def test_good_firmware_passes_the_fault_scenario():
    assert scenario(fw_source("ir_rc5_rx.pasm"))


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new = FAULTS[name]
    src = fw_source("ir_rc5_rx.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    try:
        ok = scenario(bad)
    except Exception:
        ok = False
    assert not ok, name
