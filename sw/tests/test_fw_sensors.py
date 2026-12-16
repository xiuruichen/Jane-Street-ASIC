"""P10: output-only field protocols decoded by sigrok (Wiegand, DALI, servo PWM,
stepper STEP/DIR, quadrature). Time-scaled where the real protocol is slow: the
firmware divider is scaled by the ``FCLK`` define and the VCD time base by the same
factor, so the decoder sees the real timing."""
import dataclasses

import pytest

from fw_helpers import Bench, build
from fw_models import first_change, sigrok_run
from polyglot.crc import CrcConfig
from polyglot.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
FS = 2_000_000                       # pretend clock for scaled tests (30x faster)
ODD_PARITY_1BIT = CrcConfig(1, 1, 1, False, False, 0, 0)   # x + 1, init 1


def run_prog(src, words, clks, nets, fclk=60_000_000, ring=32, cfg_fix=None, **defs):
    prog = build(src, FCLK=fclk, **defs)
    if cfg_fix:
        prog = dataclasses.replace(prog, config=cfg_fix(prog.config))
    b = Bench(f_clk=fclk)               # scaled-clock builds (FCLK < 60 MHz) run on a scaled chip clock
    for name, fn in nets.items():
        b.add_net(name, fn)
    b.load(0, prog, tx_ring=(0, ring))
    b.host.tx_push(0, words)
    b.host.start(1)
    b.run(clks)
    return b, prog


# ---- Wiegand ---------------------------------------------------------------------
def wiegand_frame(data24):
    bits = [(data24 >> (23 - i)) & 1 for i in range(24)]
    p1 = sum(bits[:12]) & 1                 # even parity over the first 12
    p2 = 1 - (sum(bits[12:]) & 1)           # odd parity over the last 12
    return [p1] + bits + [p2]


def run_wiegand(cards):
    fclk = FS
    return run_prog("wiegand_tx.pasm", cards, int((len(cards) * 0.032 + 0.004) * fclk),
                    {"d0": lambda b: b.pin(13), "d1": lambda b: b.pin(14)}, fclk=fclk,
                    cfg_fix=lambda c: dataclasses.replace(c, crc_b=ODD_PARITY_1BIT))


def wiegand_pulses(b):
    """Reference decoder: a low pulse on D0 is a 0, on D1 a 1 (from the trace)."""
    ev = []
    for n, bit in (("d0", 0), ("d1", 1)):
        ev += [(c, bit) for c, v in b.rec.changes[n] if v == 0 and c > 4000]
    return [bit for c, bit in sorted(ev)]


CARDS = [0x123456, 0xFFFFFF, 0x000000, 0xA5A5A5]


def test_wiegand26_frames_and_parity():
    b, prog = run_wiegand(CARDS)
    bits = wiegand_pulses(b)
    assert bits == [x for c in CARDS for x in wiegand_frame(c)]


@needs_sigrok
def test_wiegand_sigrok(tmp_path):
    b, prog = run_wiegand(CARDS[:2])
    start = min(c for n in ("d0", "d1") for c, v in b.rec.changes[n] if v == 0 and c > 4000) - 3000
    out = sigrok_run(tmp_path, b, ["d0", "d1"], "wiegand:d0=d0:d1=d1:active=low:bitwidth_ms=1",
                     "wiegand=bits", start=start, f_clk=FS, real=True, downsample=100)
    exp = [str(x) for c in CARDS[:2] for x in wiegand_frame(c)]
    assert [t for d, t in out] == exp, ([t for d, t in out], exp)


# ---- DALI --------------------------------------------------------------------------
def run_dali(frames, pol="manch"):
    fclk = FS
    words = [a << 8 | d for a, d in frames]
    return run_prog("dali_tx.pasm", words, int((len(frames) * 0.025 + 0.01) * fclk),
                    {"dali": lambda b: b.pin(14)}, fclk=fclk)


def dali_decode(tmp_path, b, polarity="active-low"):
    start = first_change(b.rec, "dali", 0) - 2000
    return sigrok_run(tmp_path, b, ["dali"], f"dali:dali=dali:polarity={polarity}",
                      "dali=address:dali=command:dali=raw:dali=startbit",
                      start=start, f_clk=FS, real=True, downsample=50)


@needs_sigrok
def test_dali_sigrok(tmp_path):
    frames = [(0xFE, 0x05), (0x01, 0xA0), (0xA3, 0x00)]
    b, prog = run_dali(frames)
    txt = [t for d, t in dali_decode(tmp_path, b)]
    assert [t for t in txt if t.startswith("Raw data")] == [f"Raw data: {x:02X}" for f in frames for x in f]
    assert txt.count("Startbit: 1") == 2 * len(frames)


US = 1_000_000                          # 1 us tick rate for the servo/stepper builds


# ---- servo / PWM ---------------------------------------------------------------------
def run_servo(widths, frames=4):
    fclk = 2 * US                        # tick = 2 clks = 1 us (the divider minimum is 2 clks)
    return run_prog("pwm_servo.pasm", widths, int((20000 * frames + 3000) * 2), {"pwm": lambda b: b.pin(14)},
                    fclk=fclk)


def pwm_widths(b):
    ch = b.rec.changes["pwm"]
    out = []
    for (c0, v0), (c1, v1) in zip(ch, ch[1:]):
        if v0 == 1 and v1 == 0:
            out.append((c1 - c0) // 2)   # clks -> us
    return out


def test_servo_widths_and_period():
    b, prog = run_servo([1000, 2000], frames=5)
    ch = [c // 2 for c, v in b.rec.changes["pwm"] if v == 1 and c > 200]
    w = pwm_widths(b)
    assert w[0] == 1000 + 5 - 1 or abs(w[0] - 1005) <= 6   # first frame: the queued width
    assert [round(x, -1) for x in w[:3]] == [1000, 2000, 2000]   # width held when none queued
    periods = [b2 - a for a, b2 in zip(ch, ch[1:])]
    assert all(abs(p - 20000) <= 12 for p in periods), periods


@needs_sigrok
def test_servo_sigrok_pwm(tmp_path):
    b, prog = run_servo([1500], frames=4)
    start = first_change(b.rec, "pwm", 1) - 50
    out = sigrok_run(tmp_path, b, ["pwm"], "pwm:data=pwm", "pwm=duty-cycle:pwm=period",
                     start=start, f_clk=2 * US, real=True, downsample=10)
    duty = [float(t.rstrip("%")) for d, t in out if t.endswith("%")]
    assert duty and all(abs(x - 7.5) < 0.1 for x in duty), out[:6]
    per = [t for d, t in out if not t.endswith("%")]
    assert per and all("20" in t for t in per), per[:3]


# ---- stepper STEP/DIR --------------------------------------------------------------
def run_stepper(moves):
    words = [n | d << 15 for n, d in moves]
    clks = 2 * (sum(n * 1000 + 3000 for n, d in moves) + 5000)   # 2 clks per 1 us tick
    return run_prog("stepper_stepdir.pasm", words, clks, {"step": lambda b: b.pin(14), "dir": lambda b: b.pin(13)},
                    fclk=2 * US)


def step_events(b):
    """Reference: (dir at the rising STEP edge) for every step."""
    out = []
    for c, v in b.rec.changes["step"]:
        if v == 1:
            out.append((c // 2, b.rec.level_at("dir", c)))   # clks -> us
    return [(c, d) for c, d in out if c > 50]


def test_stepper_counts_direction_and_ramp():
    b, prog = run_stepper([(30, 0), (20, 1), (1, 0)])
    ev = step_events(b)
    assert [d for c, d in ev] == [0] * 30 + [1] * 20 + [0]
    iv = [b2 - a for (a, _), (b2, _) in zip(ev[:30], ev[1:30])]
    assert iv[0] > iv[5] > iv[14] and iv[-1] == iv[-2]            # ramps down then cruises
    assert abs(iv[-1] - (400 + 11)) <= 1 and abs(iv[0] - (2000 + 14)) <= 1   # 11 ticks overhead, 14 while ramping


@needs_sigrok
def test_stepper_sigrok_position(tmp_path):
    b, prog = run_stepper([(30, 0), (12, 1)])
    start = step_events(b)[0][0] - 100
    out = sigrok_run(tmp_path, b, ["step", "dir"], "stepper_motor:step=step:dir=dir:unit=steps",
                     "stepper_motor=position", start=start * 2, f_clk=2 * US, real=True, downsample=10)
    pos = [t for d, t in out]
    assert pos, out
    nums = [int(float(t.split()[0])) for t in pos if t[0] in "-0123456789"]
    # sigrok counts DIR=0 as the negative direction: -30 after the first move, -18 at the end
    # sigrok annotates a position at the next edge, so the final step stays open
    assert min(nums) == -30 and nums[-1] == -19, (nums[:5], nums[-5:])


# ---- quadrature -----------------------------------------------------------------------
def run_quad(moves):
    words = [n | d << 15 for n, d in moves]
    fclk = 1_000_000
    return run_prog("quadrature_gen.pasm", words, sum(n * 160 for n, d in moves) // 10 * 10 + 4000,
                    {"a": lambda b: b.pin(13), "b": lambda b: b.pin(14)}, fclk=fclk)


def quad_count(b):
    """Reference quadrature decoder: +1 / -1 per Gray transition."""
    seq = {(0, 1): 1, (1, 3): 1, (3, 2): 1, (2, 0): 1, (1, 0): -1, (3, 1): -1, (2, 3): -1, (0, 2): -1}
    ts = sorted({c for n in ("a", "b") for c, v in b.rec.changes[n]})
    pos, last = 0, 0
    for c in ts:
        if c < 50:
            continue
        st = b.rec.level_at("a", c) | b.rec.level_at("b", c) << 1
        if last is not None and st != last:
            pos += seq[(last, st)]
        last = st
    return pos


def test_quadrature_counts():
    b, prog = run_quad([(25, 0), (10, 1)])
    assert quad_count(b) == 4 * 25 - 4 * 10


@needs_sigrok
def test_quadrature_sigrok_graycode(tmp_path):
    b, prog = run_quad([(3, 0), (1, 1)])
    start = first_change(b.rec, "b", 1) - 100
    out = sigrok_run(tmp_path, b, ["a", "b"], "graycode:d0=a:d1=b:edges=4", "graycode=count",
                     start=start, f_clk=1_000_000, real=True, downsample=10)
    cnt = [int(t) for d, t in out]
    # 3 forward cycles = counts 0..12, then one reverse cycle walks back down; the
    # decoder annotates a count when the next edge arrives, so the last one (8) is open
    assert cnt == list(range(13)) + [11, 10, 9], cnt
