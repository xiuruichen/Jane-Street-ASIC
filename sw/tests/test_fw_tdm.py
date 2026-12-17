"""TDM audio transmitter firmware (``tdm_audio_tx.pasm``): 8 channels x 16 bit at 48 kHz, real 60 MHz clock.

Oracles: sigrok-cli ``tdm_audio`` (8 channels, 16 bit, rising edge) and an independent bit-level decoder in this file (sample SD
on every rising BCLK, start a frame when FS is seen high). Frame rate and BCLK are measured from the trace."""
import random

import pytest

from fw_helpers import Bench, build, fw_source
from fw_models import first_change, sigrok_run
from polyglot.asm import assemble
from polyglot.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
F = 60_000_000


def frames_of(n, seed=1):
    r = random.Random(seed)
    fr = [[r.randrange(65536) for _ in range(8)] for _ in range(n)]
    fr[0] = [0x0000, 0xFFFF, 0x8000, 0x0001, 0x7FFF, 0xAAAA, 0x5555, 0x1234]
    return fr


def words_of(frames):
    return [fr[2 * i] << 16 | fr[2 * i + 1] for fr in frames for i in range(4)]


def run(frames, source=None):
    prog = build("tdm_audio_tx.pasm") if source is None else assemble(source)
    b = Bench()
    for n, p in (("bclk", 0), ("fs", 1), ("sd", 2)):
        b.add_net(n, lambda b, p=p: b.pin(p))
    b.load(0, prog, tx_ring=(0, 64))
    b.host.tx_push(0, words_of(frames))
    b.host.start(1)
    b.run(len(frames) * 1250 + 3000)
    return b


def decode(b):
    """Reference receiver: SD sampled on rising BCLK; a rising FS (seen at a rising BCLK) starts a frame on the NEXT bit."""
    rises = [c for c, v in b.rec.changes["bclk"] if v == 1 and c > 200]
    out, cur, bits, last_fs = [], None, [], 0
    for c in rises:
        fs = b.rec.level_at("fs", c - 1)
        sd = b.rec.level_at("sd", c - 1)
        if cur is not None:
            bits.append(sd)
            if len(bits) == 128:
                out.append([int("".join(map(str, bits[16 * i:16 * i + 16])), 2) for i in range(8)])
                cur, bits = None, []
        if fs and not last_fs:
            cur, bits = True, []
        last_fs = fs
    return out


FRAMES = frames_of(5)


def test_independent_decoder_sees_the_samples():
    b = run(FRAMES)
    got = decode(b)
    # the first frame has no leading sync, so decoding starts with frame 2
    assert got[: len(FRAMES) - 1] == FRAMES[1:], (got[:2], FRAMES[1:3])


def test_frame_rate_is_48khz_and_bclk_is_6mhz():
    b = run(FRAMES)
    fs = [c for c, v in b.rec.changes["fs"] if v == 1 and c > 200]
    per = [y - x for x, y in zip(fs, fs[1:])]
    assert per and all(1249 <= p <= 1251 for p in per), per               # 48 kHz = 1250 clks, within 0.1 %
    rises = [c for c, v in b.rec.changes["bclk"] if v == 1 and c > 200]
    bits = [y - x for x, y in zip(rises, rises[1:])]
    regular = [p for p in bits if p < 12]
    assert regular and all(9 <= p <= 10 for p in regular), sorted(set(bits))        # 6.16 MHz = 9.73 clks
    assert len([p for p in bits if p >= 12]) in (len(FRAMES) - 1, len(FRAMES))     # one longer high phase per frame


@needs_sigrok
def test_sigrok_tdm_audio_decodes_the_samples(tmp_path):
    b = run(FRAMES)
    start = first_change(b.rec, "fs", 1) - 40
    out = sigrok_run(tmp_path, b, ["bclk", "fs", "sd"], "tdm_audio:clock=bclk:frame=fs:data=sd:bps=16:channels=8:edge=rising",
                     "tdm_audio=ch0:tdm_audio=ch1:tdm_audio=ch2:tdm_audio=ch3:tdm_audio=ch4:tdm_audio=ch5:tdm_audio=ch6:tdm_audio=ch7",
                     start=start, real=True, downsample=1)
    vals = [int(t.split(": ")[1], 16) for d, t in out]
    flat = [x for fr in FRAMES[1:] for x in fr]
    assert len(vals) >= 16 and vals[: len(flat)] == flat[: len(vals)], (vals[:10], flat[:10])


FAULTS = {
    "frame sync not leading (late)": ("    out pins, 1 side 2              ; the last bit of the frame, FS high\n    nop side 3",
                                      "    out pins, 1 side 0              ; the last bit of the frame, FS high\n    nop side 1"),
    "bit order reversed": ("    out_shift_right=0", "    out_shift_right=1"),
    "one bit short per frame": ("    set x, 126 side 1", "    set x, 125 side 1"),
    "data changes on the rising edge": ("    out pins, 1 side 0\n    jmp x-- l side 1", "    out pins, 1 side 1\n    jmp x-- l side 0"),
    "divider off by 1 %": ("    div=4.86328125", "    div=4.91"),
}


def scenario_ok(source):
    b = run(FRAMES, source=source)
    got = decode(b)
    fs = [c for c, v in b.rec.changes["fs"] if v == 1 and c > 200]
    per = [y - x for x, y in zip(fs, fs[1:])]
    return got[: len(FRAMES) - 1] == FRAMES[1:] and bool(per) and all(1249 <= p <= 1251 for p in per)


def test_good_firmware_passes_the_fault_scenario():
    assert scenario_ok(fw_source("tdm_audio_tx.pasm"))


@pytest.mark.parametrize("name", list(FAULTS))
def test_planted_fault_is_detected(name):
    old, new = FAULTS[name]
    src = fw_source("tdm_audio_tx.pasm")
    assert old in src, name
    bad = src.replace(old, new, 1)
    assemble(bad)
    try:
        ok = scenario_ok(bad)
    except Exception:
        ok = False
    assert not ok, name
