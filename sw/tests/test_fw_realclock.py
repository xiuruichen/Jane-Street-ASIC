"""P10: tests at the REAL 60 MHz clock that assert the spec timing numbers stated in the
firmware headers on the recorded pin trace. The scaled-clock tests elsewhere check the
protocol content quickly; these check the real divider settings and instruction timing.
Tests that need more than about 20 s are marked slow."""
import dataclasses

import pytest

from fw_helpers import Bench, build, stim_device
from fw_models import first_change, sigrok_run
from polyglot.trace import have_sigrok
from test_fw_ir import nec_word, nec_wave, run_nec, run_nec_rx, run_rc5, rc5_word
from test_fw_sensors import (ODD_PARITY_1BIT, run_prog, wiegand_frame, wiegand_pulses, CARDS,
                             dali_decode, quad_count)

F = 60_000_000
needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
US = F // 1_000_000                     # clks per microsecond


def near(x, want, tol, what=""):
    assert abs(x - want) <= tol, f"{what}: {x} vs {want} +-{tol}"


def edges(b, net, after=0):
    return [(c, v) for c, v in b.rec.changes[net] if c > after]


# ---- NEC TX ---------------------------------------------------------------------------
def carrier_bursts(ch, period):
    """Group carrier edges into bursts. Returns (first_rise, last_fall, n_rises) per burst."""
    out, cur = [], None
    for c, v in ch:
        if cur and c - cur[1] < 1.5 * period:
            cur[1] = c
            cur[2] += v == 1
        else:
            if cur:
                out.append(tuple(cur))
            cur = [c, c, 1 if v == 1 else 0]
    out.append(tuple(cur))
    return out


@pytest.mark.slow
def test_nec_tx_real_clock_spec_timing():
    b, prog = run_nec([(0x59, 0x16)], F, tail_ms=0)
    P = F / 38000
    bursts = carrier_bursts(edges(b, "ir", 100), P)
    assert len(bursts) == 34                                      # leader + 32 bits + stop
    # 38 kHz carrier measured over the leader burst
    f0, l0, n0 = bursts[0]
    near((l0 - f0 - P / 2) / (n0 - 1), P, 2, "carrier period (clks)")
    dur = [(l - f) + P / 2 for f, l, n in bursts]                  # first rise to end of the last high half... 
    space = [bursts[i + 1][0] - (bursts[i][1] + P / 2) for i in range(len(bursts) - 1)]
    near(dur[0], 9000 * US, 0.02 * 9000 * US, "leader burst")
    near(space[0], 4500 * US, 0.02 * 4500 * US, "leader space")
    for d in dur[1:]:
        near(d, 562.5 * US, 0.025 * 562.5 * US, "bit burst")
    word = 0
    for i, s in enumerate(space[1:33]):
        long = s > 1100 * US
        near(s, (1687.5 if long else 562.5) * US, 0.025 * 1687.5 * US, "bit space")
        word |= long << i
    assert word == nec_word(0x59, 0x16)


# ---- NEC RX ---------------------------------------------------------------------------
@pytest.mark.slow
@pytest.mark.parametrize("scale,repeats", [(1.0, 1), (1.3, 0), (0.76, 0)])
def test_nec_rx_real_clock(scale, repeats):
    b, prog, got = run_nec_rx([(0x59, 0x16)], F, repeats=repeats, scale=scale)
    assert got == [nec_word(0x59, 0x16)] + [0xFFFFFFFF] * repeats


# ---- RC-5 -----------------------------------------------------------------------------
def test_rc5_tx_real_clock_manchester_grid():
    w = rc5_word(1, 21, 17)
    b, prog = run_rc5([w], F)
    half = F / 1125                                   # 889 us half bit = 53333.3 clks
    ch = edges(b, "ir", 100)
    # decode on the half-bit grid: a 1 is low then high
    first = ch[0][0]
    for c, v in ch:
        k = round((c - first) / half)
        near(c - first, k * half, 4, "edge on the 889 us grid")
    bits = [(w >> (13 - i)) & 1 for i in range(14)]
    # level in the middle of each half
    lv = b.rec.level_at
    # S1 is a 1: low->high, so the first edge is the rise in the middle of bit 0
    mid0 = first - half                               # start of bit 0
    got = [1 if lv("ir", int(mid0 + i * 2 * half + half * 1.5)) == 1 else 0 for i in range(14)]
    assert got == bits
    near(14 * 2 * half / US / 1000, 24.89, 0.02, "frame ms")


# ---- Wiegand --------------------------------------------------------------------------
def test_wiegand_real_clock_pulse_and_period():
    b, prog = run_prog("wiegand_tx.pasm", CARDS[:1], int(0.030 * F),
                       {"d0": lambda b: b.pin(13), "d1": lambda b: b.pin(14)},
                       cfg_fix=lambda c: dataclasses.replace(c, crc_b=ODD_PARITY_1BIT))
    assert wiegand_pulses(b) == wiegand_frame(CARDS[0])
    falls = sorted((c, n) for n in ("d0", "d1") for c, v in b.rec.changes[n] if v == 0 and c > 4000)
    rises = {n: [c for c, v in b.rec.changes[n] if v == 1 and c > 4000] for n in ("d0", "d1")}
    for (c, n) in falls:
        r = min(x for x in rises[n] if x > c)
        near(r - c, 100 * US, 2, "pulse width")
    for (c0, _), (c1, _) in zip(falls, falls[1:]):
        near(c1 - c0, 1000 * US, 2, "bit period")


# ---- DALI -----------------------------------------------------------------------------
@pytest.mark.slow
def test_dali_real_clock_bit_stop_and_gap(tmp_path):
    frames = [(0xFE, 0x05), (0x01, 0xA0)]
    words = [a << 8 | d for a, d in frames]
    b, prog = run_prog("dali_tx.pasm", words, int(0.060 * F), {"dali": lambda b: b.pin(14)})
    ch = edges(b, "dali", 100)
    half = F / 2400                                   # 416.7 us
    near(min(c1 - c0 for (c0, _), (c1, _) in zip(ch, ch[1:])), half, 3, "shortest half bit")
    # frame starts at the first falling edge (start bit 1 is low then high)
    up = next(c for c, v in ch if v == 1)                # the line is idle high; ignore the power-up low
    ch = [(c, v) for c, v in ch if c >= up]
    # frames are separated by the long idle (stop + inter-frame gap)
    gaps = [(c0, c1 - c0) for (c0, _), (c1, _) in zip(ch, ch[1:]) if c1 - c0 > 8 * half]
    assert len(gaps) == 1, gaps
    last1, idle = gaps[0]
    # the last half bit of frame 1 may still be part of the frame, so subtract it
    assert idle - half >= 9.17e-3 * F, idle / US                 # 22 Te = 9.17 ms between forward frames
    assert idle - half >= 2 * 2 * half                           # at least 2 bit times of stop
    assert 32 * half <= idle <= 45 * half, idle / half               # 32 idle slots + the next frame's setup
    if have_sigrok():
        start = ch[0][0] - 2000
        out = sigrok_run(tmp_path, b, ["dali"], "dali:dali=dali:polarity=active-low",
                         "dali=raw:dali=startbit", start=start, f_clk=F, real=True, downsample=500)
        txt = [t for d, t in out]
        assert [t for t in txt if t.startswith("Raw data")] == [f"Raw data: {x:02X}" for fr in frames for x in fr]


# ---- servo ----------------------------------------------------------------------------
@pytest.mark.slow
def test_servo_real_clock_width_and_period():
    b, prog = run_prog("pwm_servo.pasm", [1000, 2000], int(0.070 * F), {"pwm": lambda b: b.pin(14)})
    ch = edges(b, "pwm", 100)
    rises = [c for c, v in ch if v == 1]
    highs = [c1 - c0 for (c0, v0), (c1, v1) in zip(ch, ch[1:]) if v0 == 1]
    assert [round(h / US) for h in highs[:3]] == [1003, 2003, 2003]          # W + 3 ticks
    for r0, r1 in zip(rises, rises[1:]):
        near(r1 - r0, 20008 * US, 2, "frame period")


# ---- stepper --------------------------------------------------------------------------
def test_stepper_real_clock_step_width_and_ramp():
    b, prog = run_prog("stepper_stepdir.pasm", [6], int(0.016 * F), {"step": lambda b: b.pin(14), "dir": lambda b: b.pin(13)})
    ch = edges(b, "step", 100)
    rises = [c for c, v in ch if v == 1]
    highs = [c1 - c0 for (c0, v0), (c1, v1) in zip(ch, ch[1:]) if v0 == 1]
    assert len(rises) == 6
    for h in highs:
        near(h, 4 * US, 2, "STEP high")
    iv = [round((b2 - a) / US) for a, b2 in zip(rises, rises[1:])]
    assert iv[0] == 2000 + 14 and all(x - y == 100 for x, y in zip(iv, iv[1:])), iv


# ---- quadrature -----------------------------------------------------------------------
def test_quadrature_real_clock_count_rate():
    b, prog = run_prog("quadrature_gen.pasm", [3], int(0.003 * F), {"a": lambda b: b.pin(13), "b": lambda b: b.pin(14)})
    ts = sorted({c for n in ("a", "b") for c, v in b.rec.changes[n] if c > 100})
    ts = [t for t in ts]
    iv = [t1 - t0 for t0, t1 in zip(ts, ts[1:])]
    assert len(iv) >= 11
    for x in iv[:11]:
        near(x, 40 * US, 2, "count interval")


# ---- LCD ------------------------------------------------------------------------------
@pytest.mark.slow
def test_lcd_real_clock_init_delays_and_byte_wait():
    chars = [(1, ord("H")), (0, 0x01), (1, ord("i"))]
    prog = build("hd44780_4bit.pasm")
    b = Bench()
    for n, p in (("d4", 0), ("d5", 1), ("d6", 2), ("d7", 3), ("e", 4), ("rs", 5)):
        b.add_net(n, lambda b, p=p: b.pin(p))
    b.load(0, prog, tx_ring=(0, 16))
    b.host.tx_push(0, [rs << 31 | v << 23 for rs, v in chars])
    t_start = b.host.cycle
    b.host.start(1)
    b.run(int(0.075 * F))
    rise = [c for c, v in b.rec.changes["e"] if v == 1 and c > 100]
    fall = [c for c, v in b.rec.changes["e"] if v == 0 and c > 100]
    near((rise[0] - t_start) / (F / 1000), 42.2, 1.0, "power-on wait (ms)")
    assert 4.1 * (F / 1000) <= rise[1] - fall[0] <= 4.5 * (F / 1000), (rise[1] - fall[0]) / (F / 1000)   # > 4.1 ms
    assert 100 * US <= rise[2] - fall[1] <= 140 * US, (rise[2] - fall[1]) / US                          # > 100 us
    for r, f in zip(rise, fall):
        near(f - r, 20 * US, 4, "E high (>= 230 ns required)")
    # byte wait: low nibble E fall to the next byte's first E rise >= 1.64 ms (slowest instruction)
    for i in range(5, len(rise) - 1, 2):                          # rise[i] = low nibble of a byte
        assert rise[i + 1] - fall[i] >= 1.64 * (F / 1000), (i, (rise[i + 1] - fall[i]) / (F / 1000))


# ---- SENT -----------------------------------------------------------------------------
def test_sent_real_clock_3us_tick():
    from test_fw_field import SENT_CRC, SENT_FRAMES, sent_crc4
    frames = SENT_FRAMES[:2]
    words = [st << 24 | sum(n << (20 - 4 * i) for i, n in enumerate(d)) for st, d in frames]
    b, prog = run_prog("sent_tx.pasm", words, int(0.002 * F), {"sig": lambda b: b.pin(14)},
                       cfg_fix=lambda c: dataclasses.replace(c, crc_a=SENT_CRC))
    ch = edges(b, "sig", 100)
    falls = [c for c, v in ch if v == 0]
    iv = [(b2 - a) / (3 * US) for a, b2 in zip(falls, falls[1:])]
    k = next(i for i, x in enumerate(iv) if abs(x - 56) < 0.1)
    st, d = frames[0]
    nibs = [round(x - 12) for x in iv[k + 1:k + 9]]
    assert nibs[0] == st and nibs[1:7] == d and nibs[7] == sent_crc4(d)
    lows = [c1 - c0 for (c0, v0), (c1, v1) in zip(ch, ch[1:]) if v0 == 0 and c0 >= falls[k]]
    assert len(lows) >= 9
    for l in lows[:9]:
        near(l, 5 * 3 * US, 2, "low phase = 5 ticks")


# ---- I2S ------------------------------------------------------------------------------
def test_i2s_real_clock_sample_rate():
    from test_fw_spi_family import run_i2s, SAMPLES
    b, prog = run_i2s(SAMPLES)
    ws = [c for c, v in b.rec.changes["ws"] if v == 0 and c > 3000]
    fr = [y - x for x, y in zip(ws, ws[1:])]
    assert len(fr) >= 2
    for f in fr:
        near(f, F / 48000, 2, "frame clks (48 kHz)")
    bc = [c for c, v in b.rec.changes["bclk"] if v == 1 and c > 3000]
    near(sorted(y - x for x, y in zip(bc, bc[1:]))[len(bc) // 2], 2 * 18.65625, 2, "BCLK period")
