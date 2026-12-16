"""Sony SIRC receiver firmware (``ir_sirc_rx.pasm``).

Oracle: the stimulus is built in the test from the SB-Projects SIRC timing table (start mark 2400 us, spaces 600 us, bit
marks 600 us for 0 and 1200 us for 1, LSB first, 12, 15 or 20 bits) and shares no code with the firmware. sigrok has no
SIRC decoder, so the 12 bit stimulus is validated by the independent pulse-width decoder of ``test_fw_sirc.py`` (written for
the transmitter) before the firmware words are compared. Fast tests use a 1 MHz pretend clock (the divider scales, the
instruction stream is the same); one frame runs at the real 60 MHz clock."""
import pytest

from fw_helpers import Bench, build, fw_source, stim_device
from polyglot.asm import assemble
from test_fw_sirc import decode, pulses

U = 600.0


def wave(frames, fclk, start, scale=1.0, noise_us=(), gap_us=45_000):
    """Receiver output events (clk, level): idle high, burst low. ``frames``: (value, nbits)."""
    ev, t, cur = [(0, 1)], float(start), 1
    per = fclk / 1e6 * scale

    def level(v, us):
        nonlocal t, cur
        if v != cur:
            ev.append((round(t), v))
            cur = v
        t += us * per

    for n in noise_us:
        level(0, n)
        level(1, 3000)
    for value, nbits in frames:
        level(0, 4 * U)
        level(1, U)
        for i in range(nbits):
            level(0, 2 * U if value >> i & 1 else U)
            level(1, U)
        level(1, gap_us)
    return ev, round(t)


def run(frames, fclk=1_000_000, source=None, **kw):
    prog = build("ir_sirc_rx.pasm", FCLK=fclk) if source is None else assemble(source.replace("FCLK 60000000", f"FCLK {fclk}"))
    b = Bench()
    b.ext_ui = 1
    b.add_net("ir", lambda b: b.ext_ui & 1)
    b.load(0, prog, rx_ring=(0, 32))
    b.host.start(1)
    ev, end = wave(frames, fclk, b.host.cycle + 2000, **kw)
    b.devices.append(stim_device(ev, 8))
    b.run(end - b.host.cycle + int(0.005 * fclk))
    return b, b.drain_rx(0, 2 * len(frames), limit=5000)


def expect(frames):
    return [w for v, n in frames for w in (v, n)]


F12 = [(0x15 | 0x01 << 7, 12), (0, 12), (0x7F | 0x1F << 7, 12), (0x2A | 0x0B << 7, 12)]
MIXED = [(0x15 | 0x01 << 7, 12), (0x55 | 0x0A << 7 | 0x7 << 12 & 0x7FFF, 15), (0x1A5A5 & 0xFFFFF, 20), (0x7FF, 12)]


@pytest.mark.parametrize("scale", [1.0, 0.8, 1.2])
def test_twelve_bit_frames(scale):
    b, got = run(F12, scale=scale)
    assert got == expect(F12)


def test_twelve_fifteen_and_twenty_bit_frames():
    b, got = run(MIXED)
    assert got == expect(MIXED)


def test_noise_bursts_before_the_frame_are_ignored():
    b, got = run(F12[:2], noise_us=(300, 1200, 1700))
    assert got == expect(F12[:2])


def test_stimulus_is_a_valid_sirc_frame_per_the_independent_decoder():
    fclk = 1_000_000
    b, got = run(F12[:3], fclk)
    ch = [(c, 1 - v) for c, v in b.rec.changes["ir"]]          # receiver output is active-low
    ch = [(c, v) for c, v in ch if c > 100]
    t0 = ch[0][0]
    frames = decode(pulses(ch, fclk, t0))
    assert [(c | a << 7) for c, a, _ in frames] == [v for v, n in F12[:3]]
    assert got == expect(F12[:3])


def test_real_clock_frame():
    fclk = 60_000_000
    fr = [(0x2A | 0x0B << 7, 12)]
    b, got = run(fr, fclk, gap_us=3000)
    assert got == expect(fr)


FAULTS = {
    "bit threshold too short (every bit a 1)": ("    setr tmr, 32\n", "    setr tmr, 10\n"),
    "bit threshold too long (every bit a 0)": ("    setr tmr, 32\n", "    setr tmr, 60\n"),
    "frame end too early (space of 0.6 ms ends it)": ("    setr tmr, 72\n    wait 0 pin 0 timeout done", "    setr tmr, 15\n    wait 0 pin 0 timeout done"),
    "noise accepted as start": ("    setr tmr, 72\n    wait 1 pin 0 timeout lead", "    setr tmr, 5\n    wait 1 pin 0 timeout lead"),
    "bit count not counted": ("    add x, 1\n", "    nop\n"),
    "no padding (bits not right aligned)": ("    jmp y-- done\n", "    nop\n"),
    "bit order reversed": ("    in_shift_right=1", "    in_shift_right=0"),
    "ones not shifted in": ("    in osr, 1\n", "    in null, 1\n"),
}


def scenario(source):
    fr = [(0x15 | 0x01 << 7, 12), (0x2A5 | 0x3 << 10, 15), (0xABCDE & 0xFFFFF, 20)]
    b, got = run(fr, source=source, noise_us=(500,), gap_us=20_000)
    return got == expect(fr)


def test_good_firmware_passes_the_fault_scenario():
    assert scenario(fw_source("ir_sirc_rx.pasm"))


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new = FAULTS[name]
    src = fw_source("ir_sirc_rx.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    try:
        ok = scenario(bad)
    except Exception:
        ok = False
    assert not ok, name
