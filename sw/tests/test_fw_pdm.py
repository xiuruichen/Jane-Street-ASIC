"""P10: PDM transmitter at the real 60 MHz clock: clock timing from the trace and an
independent windowed-average decimator (self-oracle) for the audio content."""
import pytest

from fw_helpers import Bench, build

F = 60_000_000


def run_pdm(samples, ring=64):
    prog = build("pdm_tx.pasm")
    b = Bench()
    b.add_net("clk", lambda b: b.pin(13))
    b.add_net("dat", lambda b: b.pin(14))
    b.load(0, prog, tx_ring=(0, ring))
    b.host.tx_push(0, samples)
    b.host.start(1)
    b.run(len(samples) * 1250 + 4000)
    return b, prog


def bitstream(b):
    """Reference receiver: sample DATA at every rising CLK edge."""
    rises = [c for c, v in b.rec.changes["clk"] if v == 1 and c > 1500]
    return rises, [b.rec.level_at("dat", c - 1) for c in rises]


def test_pdm_clock_2_4_mhz_and_sample_period():
    b, prog = run_pdm([0x4000] * 12)
    rises, bits = bitstream(b)
    per = [y - x for x, y in zip(rises, rises[1:])]
    assert all(p == 25 for p in per), sorted(set(per))                   # 2.4 MHz, no jitter
    ch = [(c, v) for c, v in b.rec.changes["clk"] if c > 1500]
    highs = {c1 - c0 for (c0, v0), (c1, v1) in zip(ch, ch[1:]) if v0 == 1}
    assert highs == {11}                                                 # 44 percent duty


@pytest.mark.parametrize("level", [0, 0x1000, 0x4000, 0x6000, 0x7FFF])
def test_pdm_density_follows_sample(level):
    n = 16
    b, prog = run_pdm([level] * n)
    rises, bits = bitstream(b)
    window = bits[50:50 * (n - 2)]                                       # skip the start-up
    density = sum(window) / len(window)
    assert abs(density - level / 32768) < 0.01, (density, level / 32768)


def test_pdm_decimator_rebuilds_a_ramp():
    samples = [int(0x7FFF * i / 20) for i in range(21)]
    b, prog = run_pdm(samples, ring=64)
    rises, bits = bitstream(b)
    # windowed average over one sample period (50 bits), 32768 scale
    out = [sum(bits[i * 50:(i + 1) * 50]) / 50 * 32768 for i in range(len(samples) - 1)]
    for i, o in enumerate(out):
        assert abs(o - samples[i]) < 32768 * 0.03, (i, o, samples[i])    # first-order, 50-bit window
