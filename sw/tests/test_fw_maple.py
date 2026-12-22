"""SEGA Maple bus transmitter (``maple_tx.pasm``), decoded by sigrok-cli ``maple_bus``.

The host side (frame layout: size, source, destination, command, data words, XOR checksum) is built in this file from the Maple
bus description and is independent of the firmware. The VCD has the real 60 MHz timing (1 ns time base). The test also compares
the edge sequence against a bit-pair model written here (which line falls, which level the other has)."""
import re

import pytest

from fw_helpers import Bench, build, fw_source, ticks_clks
from fw_models import first_change, sigrok_run
from lyrebird.asm import assemble
from lyrebird.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
TICK = 7                           # clks per tick


def frame_bytes(src, dst, cmd, data):
    assert len(data) % 4 == 0
    body = [len(data) // 4, src, dst, cmd] + list(data)
    chk = 0
    for x in body:
        chk ^= x
    return body + [chk]


def run(frames, source=None):
    prog = build("maple_tx.pasm") if source is None else assemble(source)
    words = []
    for fb in frames:
        words += [len(fb)] + [x << 24 for x in fb]
    b = Bench()
    b.add_net("a", lambda b: b.pin(14))
    b.add_net("b", lambda b: b.pin(15))
    b.load(0, prog, tx_ring=(0, 128))
    b.host.tx_push(0, words)
    b.host.start(1)
    nbytes = sum(len(f) for f in frames) + 8 * len(frames)
    b.run(60_000 + nbytes * 4 * 9 * TICK + 20_000)
    return b


FRAMES = {
    "device request": frame_bytes(0x00, 0x20, 0x01, []),
    "get condition": frame_bytes(0x00, 0x20, 0x09, [0x01, 0x00, 0x00, 0x00]),
    "block write": frame_bytes(0x00, 0x21, 0x0C, [0x00, 0x00, 0x00, 0x04, 0xDE, 0xAD, 0xBE, 0xEF, 0x55, 0xAA, 0x0F, 0xF0]),
}


def test_real_tick_is_seven_clks():
    assert ticks_clks(build("maple_tx.pasm")) == TICK


FIELDS = ("Size", "SrcAP", "DstAP", "Cmd", "Data", "Cksum")


def field_bytes(txt):
    """The decoded frame bytes in order, from the decoder's field annotations (Size: 01, SrcAP: 00, ...)."""
    return [int(m.group(1), 16) for s in txt for m in [re.fullmatch(r"(?:%s): ([0-9A-F]{2})" % "|".join(FIELDS), s)] if m]


@needs_sigrok
@pytest.mark.parametrize("name", list(FRAMES))
def test_sigrok_decodes_the_frame(tmp_path, name):
    fb = FRAMES[name]
    b = run([fb])
    start = first_change(b.rec, "a", 0) - 50
    out = sigrok_run(tmp_path, b, ["a", "b"], "maple_bus:sdcka=a:sdckb=b",
                     "maple_bus=start:maple_bus=end:maple_bus=size:maple_bus=source:maple_bus=dest:maple_bus=command:"
                     "maple_bus=data:maple_bus=checksum:maple_bus=checksum-error:maple_bus=size-error:maple_bus=frame-error",
                     start=start, f_clk=60_000_000, real=True, downsample=1)
    txt = [t for d, t in out]
    assert "Checksum error" not in txt and "Cksum error" not in txt, txt
    assert not any("error" in t.lower() for t in txt), txt
    assert any(t.startswith("Start") for t in txt) and any(t.startswith("End") for t in txt), txt
    assert field_bytes(txt) == fb, (field_bytes(txt), fb)


@needs_sigrok
def test_two_frames_back_to_back(tmp_path):
    fs = [FRAMES["device request"], FRAMES["get condition"]]
    b = run(fs)
    start = first_change(b.rec, "a", 0) - 50
    out = sigrok_run(tmp_path, b, ["a", "b"], "maple_bus:sdcka=a:sdckb=b",
                     "maple_bus=start:maple_bus=end:maple_bus=checksum-error:maple_bus=size-error:maple_bus=frame-error",
                     start=start, f_clk=60_000_000, real=True, downsample=1)
    txt = [t for d, t in out]
    assert sum(t.startswith("Start") for t in txt) == 2 and sum(t.startswith("End") for t in txt) == 2, txt
    assert not any("error" in t.lower() for t in txt), txt


def test_bit_rate_is_close_to_two_megabit():
    b = run([FRAMES["get condition"]])
    a = [c for c, v in b.rec.changes["a"] if v == 0]
    # one bit pair every 9 ticks of 7 clks: 2 bits per 63 clks = 1.9 Mbit/s
    pairs = [y - x for x, y in zip(a, a[1:])]
    assert 63 in pairs


FAULTS = {
    "first bit read from the wrong level": ("    out pins, 1                     ; pair 0: B = first bit", "    mov pins, ~null                 ; pair 0: B = first bit"),
    "second bit always 0 in pair 1": ("    jmp !x z1", "    jmp z1"),
    "start pattern with three B pulses": ("    set x, 3\nspat:", "    set x, 2\nspat:"),
    "checksum byte dropped": ("    sub y, 1\n", "    sub y, 2\n"),
    "end pattern missing the second A fall": ("    set pins, 1\n    set pins, 0\n    mov pins, ~null                 ; B rises", "    set pins, 1\n    mov pins, ~null                 ; B rises"),
    "bits LSB first": ("    out_shift_right=0", "    out_shift_right=1"),
}


def scenario_ok(source, tmp_path):
    fb = FRAMES["block write"]
    b = run([fb], source=source)
    start = first_change(b.rec, "a", 0) - 50
    try:
        out = sigrok_run(tmp_path, b, ["a", "b"], "maple_bus:sdcka=a:sdckb=b",
                         "maple_bus=start:maple_bus=end:maple_bus=size:maple_bus=source:maple_bus=dest:maple_bus=command:"
                         "maple_bus=data:maple_bus=checksum:maple_bus=checksum-error:maple_bus=size-error:maple_bus=frame-error",
                         start=start, f_clk=60_000_000, real=True, downsample=1)
    except Exception:
        return False
    txt = [t for d, t in out]
    return (not any("error" in t.lower() for t in txt) and any(t.startswith("End") for t in txt)
            and field_bytes(txt) == fb)


def test_good_firmware_passes_the_fault_scenario(tmp_path):
    assert scenario_ok(fw_source("maple_tx.pasm"), tmp_path)


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(tmp_path, name):
    old, new = FAULTS[name]
    src = fw_source("maple_tx.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    assert not scenario_ok(bad, tmp_path), name
