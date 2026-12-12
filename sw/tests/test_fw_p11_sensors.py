"""P11: LED strip and sensor firmware at the real 60 MHz clock: WS2811, TM1637, HX711, PWM capture,
frequency counter."""
import random

import pytest

from fw_helpers import Bench, build, stim_device
from fw_models import first_change, sigrok_run
from polyglot.refdec import ws2812_decode, ws2812_pulses
from polyglot.trace import F_CLK, have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
F = 60_000_000
US = 60


def near(x, want, tol, what=""):
    assert abs(x - want) <= tol, f"{what}: {x} vs {want} +-{tol}"


# ---- WS2811 ---------------------------------------------------------------------------
def run_ws(px, frames=1, gap_clks=9000):
    prog = build("ws2811_tx.pasm")
    b = Bench()
    b.add_net("din", lambda b: b.pin(14))
    b.load(0, prog, tx_ring=(0, 64))
    b.host.start(1)
    for _ in range(frames):
        b.host.tx_push(0, [p << 8 for p in px])
        b.run(len(px) * 150 * 24 + gap_clks)
    return b, prog


def rand_px(n, seed=1):
    r = random.Random(seed)
    return [r.randrange(1 << 24) for _ in range(n)]


def test_ws2811_nominal_timing_and_latch():
    px = [0xFFFFFF, 0x000000, 0xA5A5A5] + rand_px(9)
    b, prog = run_ws(px, frames=2)
    pulses = ws2812_pulses(b.rec.changes["din"], F_CLK)
    assert len(pulses) == 2 * 24 * len(px)
    for i, (hi, lo) in enumerate(pulses[:24 * len(px) - 1]):
        one = hi > 800
        near(hi, 1300 if one else 500, 150, f"T{int(one)}H bit {i}")   # data sheet 1200 +-150 / 500 +-150
        near(lo, 1200 if one else 2000, 150, f"T{int(one)}L bit {i}")
        near(hi + lo, 2500, 17, "400 kHz bit period")
    assert ws2812_decode(pulses, reset_ns=50_000) == [px, px]
    gap = pulses[24 * len(px) - 1][1]
    assert gap > 50_000, gap                    # reset: more than 50 us low between frames


@needs_sigrok
def test_ws2811_sigrok(tmp_path):
    from polyglot.trace import sigrok, write_vcd
    px = rand_px(6, seed=3)
    b, prog = run_ws(px)
    start = first_change(b.rec, "din", 1) - 600
    vcd = tmp_path / "ws.vcd"
    write_vcd(vcd, b.rec, ["din"], real=True, start=start)
    out = sigrok(vcd, "rgb_led_ws281x:din=din", "rgb_led_ws281x=rgb")
    got = [int(t.strip().lstrip("#"), 16) for _, t in out]
    assert got == px, (out[:3], px[:3])
