"""P10: Wiegand-26 receiver (parity on the CRC unit) at the real 60 MHz clock.
Stimulus = Python pulse trains with spec timing, validated by sigrok's wiegand decoder."""
import dataclasses

import pytest

from fw_helpers import Bench, build, stim_device
from fw_models import first_change, sigrok_run
from polyglot.crc import CrcConfig
from polyglot.trace import have_sigrok
from test_fw_sensors import wiegand_frame

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
ODD_RESIDUE_1 = CrcConfig(1, 1, 0, False, False, 0, 1)      # x + 1, init 0, accepts odd parity
US = 60


def wave(frames, pulse_us, period_us, start, gap_us):
    """Per-pin events. ``frames``: lists of bits. Returns (ev8, ev9, end clk)."""
    ev = {8: [(0, 1)], 9: [(0, 1)]}
    t = start
    for bits in frames:
        for bit in bits:
            p = 9 if bit else 8
            ev[p] += [(t, 0), (t + pulse_us * US, 1)]
            t += period_us * US
        t += gap_us * US
    return ev[8], ev[9], t


def run_rx(frames, pulse_us, period_us, gap_us=8000):
    prog = build("wiegand_rx.pasm")
    prog = dataclasses.replace(prog, config=dataclasses.replace(prog.config, crc_b=ODD_RESIDUE_1))
    b = Bench()
    b.ext_ui = 3
    b.add_net("d0", lambda b: b.ext_ui & 1)
    b.add_net("d1", lambda b: b.ext_ui >> 1 & 1)
    b.load(0, prog, rx_ring=(0, 16))
    b.host.start(1)
    e8, e9, end = wave(frames, pulse_us, period_us, b.host.cycle + 3000, gap_us)
    b.devices += [stim_device(e8, 8), stim_device(e9, 9)]
    b.run(end - b.host.cycle + 20 * 60 * 1000)
    return b, prog, b.drain_rx(0, 2 * len(frames), limit=5000)


def card_bits(card, bad_p1=False, bad_p2=False):
    f = wiegand_frame(card)
    f[0] ^= bad_p1
    f[25] ^= bad_p2
    return f


def as_words(bits):
    return int("".join(map(str, bits)), 2), len(bits)


@pytest.mark.parametrize("pulse,period", [(20, 200), (50, 400)])
def test_wiegand_rx_spec_timing_and_parity(pulse, period):
    """Spec-minimum (20 us / 200 us) and mid-range pulses: good cards, bad P1, bad P2."""
    frames = [card_bits(0x123456), card_bits(0xA5A5A5, bad_p1=True), card_bits(0x00FF00, bad_p2=True),
              card_bits(0xFFFFFF)]
    b, prog, got = run_rx(frames, pulse, period)
    exp = [(1, 1), (0, 1), (1, 0), (1, 1)]
    for i, fr in enumerate(frames):
        word, status = got[2 * i], got[2 * i + 1]
        assert word == as_words(fr)[0] and status & 255 == 26, (i, hex(word), hex(status))
        assert (status >> 8 & 1, status >> 9 & 1) == exp[i], (i, status)


def test_wiegand_rx_other_length_is_reported():
    short = card_bits(0x123456)[:20]
    b, prog, got = run_rx([short], 50, 400)
    assert got[0] == as_words(short)[0] and got[1] & 255 == 20


@needs_sigrok
def test_wiegand_rx_nominal_timing_stimulus_valid_per_sigrok(tmp_path):
    """Nominal 100 us pulses at 1 ms: sigrok decodes the stimulus; the firmware must report
    exactly the card sigrok sees."""
    card = 0xC0FFEE
    b, prog, got = run_rx([card_bits(card)], 100, 1000)
    start = first_change(b.rec, "d0", 0) if b.rec.changes["d0"] else 0
    start = min(c for n in ("d0", "d1") for c, v in b.rec.changes[n] if v == 0) - 3000
    out = sigrok_run(tmp_path, b, ["d0", "d1"], "wiegand:d0=d0:d1=d1:active=low:bitwidth_ms=1", "wiegand=bits",
                     start=start, real=True, downsample=100)
    bits = [int(t) for d, t in out]
    assert bits == card_bits(card)
    assert got[0] == as_words(bits)[0] and got[1] == 26 | 1 << 8 | 1 << 9
