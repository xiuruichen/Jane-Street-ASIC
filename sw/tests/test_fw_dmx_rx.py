"""DMX512 receiver firmware (``dmx512_rx.pasm``) at the real 60 MHz clock.

Oracle: the stimulus is built in the test from ANSI E1.11 (250 kbit/s, 8 data bits LSB first, 2 stop bits, break, mark
after break) and one packet of it is decoded independently by sigrok-cli ``dmx512``; the firmware words must equal the
start code and slot values sigrok decodes. The tests also drive what a sigrok-style decoder does not judge: breaks at and
below the 88 us receiver minimum, a slot value of 0x00 (all low data bits), several packets back to back, bit-rate
error of +-4 % and a packet cut short by the next break."""
import pytest

from fw_helpers import Bench, build, fw_source, stim_device
from fw_models import first_change, sigrok_run
from polyglot.asm import assemble
from polyglot.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
US = 60
BRK = 0x100


def wave(packets, start, brk_us=100.0, mab_us=12.0, scale=1.0, idle_us=30.0, glitches=(), gap_bits=0):
    """Events (clk, level). ``packets``: lists of bytes. ``glitches``: low pulse widths in us sent before the packet."""
    ev, t, cur = [(0, 1)], float(start), 1
    bit = 4.0 * US * scale

    def level(v, dur):
        nonlocal t, cur
        if v != cur:
            ev.append((round(t), v))
            cur = v
        t += dur

    for g in glitches:
        level(0, g * US)
        level(1, 40 * US)
    for p in packets:
        level(0, brk_us * US)
        level(1, mab_us * US)
        for byte in p:
            level(0, bit)
            for i in range(8):
                level(byte >> i & 1, bit)
            level(1, (2 + gap_bits) * bit)
        level(1, idle_us * US)
    return ev, round(t)


def run(packets, source=None, **kw):
    prog = build("dmx512_rx.pasm") if source is None else assemble(source)
    b = Bench()
    b.ext_ui = 1
    b.add_net("dmx", lambda b: b.ext_ui & 1)
    b.load(0, prog, rx_ring=(0, 32))
    b.host.start(1)
    ev, end = wave(packets, b.host.cycle + 2000, **kw)
    b.devices.append(stim_device(ev, 8))
    b.run(end - b.host.cycle + 20 * US)
    n = sum(len(p) + 1 for p in packets)
    return b, b.drain_rx(0, n, limit=5000)


def expect(packets):
    return [w for p in packets for w in [BRK] + list(p)]


PACKETS = [[0x00, 1, 2, 255, 0x55, 0x7F, 0x80], [0x00, 0, 0, 0, 0, 0, 0, 0, 9], [0xDD, 0xAA, 0x01]]


def test_packets_back_to_back():
    b, got = run(PACKETS)
    assert got == expect(PACKETS)


@pytest.mark.parametrize("scale", [0.96, 1.04])
def test_bit_rate_error(scale):
    b, got = run(PACKETS, scale=scale)
    assert got == expect(PACKETS)


def test_break_at_the_receiver_minimum_is_accepted():
    b, got = run([[0, 7, 8]], brk_us=88.5)
    assert got == expect([[0, 7, 8]])


def test_short_low_pulses_are_not_breaks():
    """40 us and 80 us lows (noise) before the packet must not make a break marker."""
    b, got = run([[0, 4, 5]], glitches=(40.0, 80.0))
    assert got == expect([[0, 4, 5]])


def test_second_break_straight_after_a_packet_with_no_idle():
    b, got = run([[0, 1], [0, 2, 3]], idle_us=0.0)
    assert got == expect([[0, 1], [0, 2, 3]])


@needs_sigrok
def test_stimulus_is_valid_dmx_per_sigrok(tmp_path):
    pkt = [0x00, 1, 2, 255, 0x55, 0x7F, 0x80]
    b, got = run([pkt], gap_bits=1)        # sigrok needs a mark bit between slots to resynchronise
    start = first_change(b.rec, "dmx", 0) - 2000
    out = sigrok_run(tmp_path, b, ["dmx"], "dmx512:dmx=dmx", "dmx512=break:dmx512=mab:dmx512=startcode:"
                     "dmx512=channel:dmx512=data:dmx512=error", start=start, real=True, downsample=10)
    txt = [t for d, t in out]
    assert not [t for t in txt if "nvalid" in t or "rror" in t], txt[:40]
    data = [int(t.split("/")[0]) for t in txt if "/ 0x" in t]
    assert data == pkt and txt.count("Break") == 1
    assert got == expect([pkt])


FAULTS = {
    "break threshold too short (noise accepted)": (".define BREAK_T 85 ", ".define BREAK_T 20 "),
    "break threshold too long (88 us rejected)": (".define BREAK_T 85 ", ".define BREAK_T 100"),
    "sample late in the bit": ("    set x, 7 [3]", "    set x, 7 [8]"),
    "sample early in the bit": ("    set x, 7 [3]", "    set x, 7 [0]"),
    "bit order reversed": ("    in_shift_right=1", "    in_shift_right=0"),
    "one data bit short": ("    set x, 7 [3]", "    set x, 6 [5]"),
    "no framing check (the break after a packet is lost)": ("    jmp pin good ", "    jmp good "),
    "break marker missing": ("    push block                      ; 0x100: break seen\n", ""),
}


def scenario(source):
    pk = [[0, 0, 0xA5, 0x5A], [0, 1, 2, 255]]
    b, got = run(pk, source=source, glitches=(60.0,), brk_us=88.5, idle_us=0.0)
    return got == expect(pk)


def test_good_firmware_passes_the_fault_scenario():
    assert scenario(fw_source("dmx512_rx.pasm"))


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new = FAULTS[name]
    src = fw_source("dmx512_rx.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    try:
        ok = scenario(bad)
    except Exception:
        ok = False
    assert not ok, name
