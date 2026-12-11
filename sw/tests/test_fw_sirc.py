"""Sony SIRC-12 transmitter (ir_sirc_tx.pasm), checked by an independent decoder.

sigrok has no SIRC decoder, so the oracle is a pulse-width decoder in this file,
written from the SB-Projects timing table and sharing no code or constants with the
firmware: start mark 2400 us, spaces 600 us, bit marks 600 us (0) / 1200 us (1),
frame start to start 45 ms, 12 bits LSB first, command (7 bits) then address (5 bits).
The fast tests run on a 1 MHz "pretend" clock (the divider is scaled; the instruction
stream is identical); the real 60 MHz run is marked slow.
"""
import pytest

from fw_helpers import Bench, build

PIN = 14
TOL = 0.02          # 2 % on every pulse


def run_sirc(words, fclk, frames_ms=None):
    prog = build("ir_sirc_tx.pasm", FCLK=fclk)
    b = Bench()
    b.add_net("ir", lambda b: b.pin(PIN))
    b.load(0, prog, tx_ring=(0, 16))
    b.host.tx_push(0, words)
    b.host.start(1)
    t0 = b.host.cycle
    b.run(int((len(words) * 0.045 + 0.004) * fclk))
    return b, t0


def pulses(changes, fclk, t0):
    """[(level, start_us, width_us)] from the net's value changes after t0."""
    ch = [(t, v) for t, v in changes if t >= t0]
    us = 1e6 / fclk
    out = []
    for (t, v), (t2, _) in zip(ch, ch[1:]):
        out.append((v, (t - t0) * us, (t2 - t) * us))
    return out


def decode(pl):
    """Independent SIRC-12 decoder: -> list of (command, address, start_us)."""
    near = lambda w, nominal: abs(w - nominal) <= TOL * nominal + 1e-9
    frames, i = [], 0
    while i < len(pl):
        lvl, start, w = pl[i]
        if lvl == 1 and near(w, 2400):
            assert i + 1 < len(pl) and pl[i + 1][0] == 0 and near(pl[i + 1][2], 600), "start space"
            bits, j = [], i + 2
            while len(bits) < 12:
                lv, _, mw = pl[j]
                assert lv == 1
                if near(mw, 600):
                    bits.append(0)
                elif near(mw, 1200):
                    bits.append(1)
                else:
                    raise AssertionError(f"bad mark width {mw} us at pulse {j}")
                if j + 1 < len(pl):
                    sp = pl[j + 1]
                    if len(bits) < 12:
                        assert sp[0] == 0 and near(sp[2], 600), f"bad space {sp}"
                    else:                       # trailing space merges with the frame gap
                        assert sp[0] == 0 and sp[2] >= 600 * (1 - TOL)
                j += 2
            val = sum(b << k for k, b in enumerate(bits))
            frames.append((val & 0x7F, val >> 7, start))
            i = j
        else:
            i += 1
    return frames


@pytest.mark.parametrize("cmd,addr", [(0x15, 0x01), (0x00, 0x00), (0x7F, 0x1F), (0x2A, 0x0B)])
def test_sirc_frame_decodes(cmd, addr):
    fclk = 1_000_000
    b, t0 = run_sirc([cmd | addr << 7], fclk)
    assert not b.chip.wr_err
    got = decode(pulses(b.rec.changes["ir"], fclk, t0))
    assert [(c, a) for c, a, _ in got] == [(cmd, addr)]


def test_sirc_repeat_period_is_45ms():
    fclk = 1_000_000
    words = [0x15 | 0x01 << 7, 0x2A | 0x0B << 7, 0x7F | 0x1F << 7]
    b, t0 = run_sirc(words, fclk)
    got = decode(pulses(b.rec.changes["ir"], fclk, t0))
    assert [(c, a) for c, a, _ in got] == [(w & 0x7F, w >> 7) for w in words]
    starts = [s for _, _, s in got]
    for a, c in zip(starts, starts[1:]):
        assert abs((c - a) - 45_000) <= 0.01 * 45_000, c - a       # SIRC: 45 ms start to start


def test_sirc_idle_low_without_data():
    fclk = 1_000_000
    b, t0 = run_sirc([], fclk)
    assert all(v == 0 for _, v in b.rec.changes["ir"] if _ >= t0)


@pytest.mark.slow
def test_sirc_real_60mhz_clock():
    b, t0 = run_sirc([0x15 | 0x01 << 7, 0x2A | 0x0B << 7], 60_000_000)
    got = decode(pulses(b.rec.changes["ir"], 60_000_000, t0))
    assert [(c, a) for c, a, _ in got] == [(0x15, 1), (0x2A, 0x0B)]
    assert abs((got[1][2] - got[0][2]) - 45_000) <= 450
