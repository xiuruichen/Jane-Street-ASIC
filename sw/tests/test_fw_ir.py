"""P10: infrared remote-control firmware (NEC TX, ...), checked by sigrok ir_nec.

The 108 ms NEC frame is too long for a unit test at 60 MHz, so the tests run the
firmware with ``FCLK`` = a smaller "pretend" clock (the divider is scaled, the
instruction stream is identical) and write the VCD with the same pretend clock,
so sigrok sees the real protocol timing. The real 60 MHz runs (spec timing asserted on
the trace) are in test_fw_realclock.py, marked slow where they take over 20 s.
"""
import pytest

from fw_helpers import Bench, build
from fw_models import first_change, sigrok_run
from polyglot.trace import have_sigrok

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
PIN = 14


def run_nec(frames, fclk, tail_ms=20.0):
    prog = build("ir_nec_tx.pasm", FCLK=fclk)
    b = Bench()
    b.add_net("ir", lambda b: b.pin(PIN))
    b.load(0, prog, tx_ring=(0, max(len(frames), 2)))
    b.host.tx_push(0, [a | c << 8 for a, c in frames])
    b.host.start(1)
    b.run(int((len(frames) * 0.112 + tail_ms / 1e3) * fclk))   # pretend seconds * clks/s
    return b, prog


def nec_frames(tmp_path, b, fclk):
    start = first_change(b.rec, "ir", 1) - 4
    return sigrok_run(tmp_path, b, ["ir"], "ir_nec:ir=ir:polarity=active-high:cd_freq=38000",
                      "ir_nec=addr:ir_nec=addr-inv:ir_nec=cmd:ir_nec=cmd-inv:ir_nec=warnings",
                      start=start, f_clk=fclk, real=True, downsample=10)


@needs_sigrok
@pytest.mark.parametrize("frames", [[(0x00, 0xFF)], [(0x59, 0x16), (0xA5, 0x3C)]])
def test_nec_tx_sigrok(tmp_path, frames):
    fclk = 1_000_000                      # 60x faster than real time
    b, prog = run_nec(frames, fclk)
    out = nec_frames(tmp_path, b, fclk)
    assert not [t for d, t in out if "error" in t.lower()], out
    got = [(t) for d, t in out]
    exp = []
    for a, c in frames:
        exp += [f"Address: 0x{a:02X}", f"Address#: 0x{a ^ 255:02X}",
                f"Command: 0x{c:02X}", f"Command#: 0x{c ^ 255:02X}"]
    got_fields = [t for t in got if t.split(":")[0] in ("Address", "Address#", "Command", "Command#")]
    assert got_fields == exp, got


# ---- NEC receiver -------------------------------------------------------------
from fw_helpers import stim_device               # noqa: E402


def nec_wave(frames, fclk, start_clk, repeats=0, scale=1.0):
    """Demodulated NEC receiver output (idle high, burst low), as events in clks.
    ``frames``: (addr, cmd). ``scale``: timing stretch (1.0 = nominal NEC)."""
    us = fclk / 1e6 * scale
    ev, t, cur = [(0, 1)], float(start_clk), 1

    def level(v, dur_us):
        nonlocal t, cur
        if v != cur:
            ev.append((round(t), v))
            cur = v
        t += dur_us * us

    def burst(n_us=562.5):
        level(0, n_us)

    for a, c in frames:
        burst(9000); level(1, 4500)
        word = a | (a ^ 255) << 8 | c << 16 | (c ^ 255) << 24
        for i in range(32):
            burst()
            level(1, 1687.5 if (word >> i) & 1 else 562.5)
        burst(); level(1, 40000)
        for _ in range(repeats):
            burst(9000); level(1, 2250); burst(); level(1, 96000)
    level(1, 0)
    return ev, round(t)


def run_nec_rx(frames, fclk, repeats=0, scale=1.0):
    prog = build("ir_nec_rx.pasm", FCLK=fclk)
    b = Bench()
    b.ext_ui = 1                                   # idle high on P8
    b.add_net("ir", lambda b: b.ext_ui & 1)
    b.load(0, prog, rx_ring=(0, 16))
    b.host.start(1)
    ev, end = nec_wave(frames, fclk, b.host.cycle + 2000, repeats, scale)
    b.devices.append(stim_device(ev, 8))
    b.run(end - b.host.cycle + int(0.01 * fclk))
    n = len(frames) * (1 + repeats)
    return b, prog, b.drain_rx(0, n, limit=5000)


def nec_word(a, c):
    return a | (a ^ 255) << 8 | c << 16 | (c ^ 255) << 24


@pytest.mark.parametrize("scale", [1.0, 0.8, 1.2])
def test_nec_rx_words(scale):
    frames = [(0x00, 0xFF), (0x59, 0x16), (0xFE, 0x01)]
    b, prog, got = run_nec_rx(frames, 1_000_000, scale=scale)
    assert got == [nec_word(a, c) for a, c in frames]


def test_nec_rx_repeat_codes():
    b, prog, got = run_nec_rx([(0x12, 0x34)], 1_000_000, repeats=2)
    assert got == [nec_word(0x12, 0x34), 0xFFFFFFFF, 0xFFFFFFFF]


@needs_sigrok
def test_nec_rx_stimulus_is_valid_nec_per_sigrok(tmp_path):
    """The independent oracle: sigrok decodes the stimulus; the firmware must
    deliver the same address/command bytes."""
    frames = [(0x59, 0x16), (0x01, 0xFE)]
    b, prog, got = run_nec_rx(frames, 1_000_000)
    start = first_change(b.rec, "ir", 0) - 4
    out = sigrok_run(tmp_path, b, ["ir"], "ir_nec:ir=ir:polarity=active-low",
                     "ir_nec=addr:ir_nec=cmd", start=start, f_clk=1_000_000, real=True,
                     downsample=10)
    sig = [int(t.split("0x")[1], 16) for d, t in out if t.startswith(("Address:", "Command:"))]
    assert sig == [x for a, c in frames for x in (a, c)]
    assert [(w & 255, w >> 16 & 255) for w in got] == frames


# ---- RC-5 transmitter ---------------------------------------------------------
def rc5_word(toggle, addr, cmd, s2=1):
    return 1 << 13 | s2 << 12 | toggle << 11 | addr << 6 | cmd


def run_rc5(words, fclk):
    prog = build("ir_rc5_tx.pasm", FCLK=fclk)
    b = Bench()
    b.add_net("ir", lambda b: b.pin(PIN))
    b.load(0, prog, tx_ring=(0, 8))
    b.host.tx_push(0, words)
    b.host.start(1)
    b.run(int((0.0249 * len(words) + 0.01) * fclk))
    return b, prog


@needs_sigrok
@pytest.mark.parametrize("words", [[rc5_word(0, 5, 35)], [rc5_word(1, 0, 0), rc5_word(0, 31, 63)]])
def test_rc5_tx_sigrok(tmp_path, words):
    fclk = 1_000_000
    b, prog = run_rc5(words, fclk)
    start = first_change(b.rec, "ir", 1) - 10
    out = sigrok_run(tmp_path, b, ["ir"], "ir_rc5:ir=ir:polarity=active-high",
                     "ir_rc5=address:ir_rc5=command:ir_rc5=togglebit-0:ir_rc5=togglebit-1:ir_rc5=startbit1:ir_rc5=startbit2",
                     start=start, f_clk=fclk, real=True, downsample=10)
    txt = [t for d, t in out]
    num = lambda pre: [int(t.split(":")[1].split()[0]) for t in txt if t.startswith(pre)]  # noqa: E731
    assert num("Address") == [w >> 6 & 31 for w in words], txt
    assert num("Command") == [w & 63 for w in words], txt
    assert num("Togglebit") == [w >> 11 & 1 for w in words], txt
    assert num("Startbit1") == [1] * len(words) and num("Startbit2") == [1] * len(words), txt
