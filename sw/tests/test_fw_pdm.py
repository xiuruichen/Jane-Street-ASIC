"""P10: PDM transmitter at the real 60 MHz clock: clock timing from the trace and an
independent windowed-average decimator (self-oracle) for the audio content."""
import pytest

from fw_helpers import Bench, build, div_floor

F = 60_000_000


@pytest.fixture(params=[2, 1], ids=["div2", "div1"])
def div(request):
    if request.param < div_floor():
        pytest.skip("divider 1 not available")
    return request.param


def run_pdm(samples, ring=64, div=2):
    prog = build("pdm_tx.pasm", DIV=div)
    b = Bench()
    b.add_net("clk", lambda b: b.pin(13))
    b.add_net("dat", lambda b: b.pin(14))
    b.load(0, prog, tx_ring=(0, ring))
    b.host.tx_push(0, samples)
    b.host.start(1)
    b.run((len(samples) * 1250 + 4000) * div)
    return b, prog


def bitstream(b, div=2):
    """Reference receiver: sample DATA at every rising CLK edge."""
    rises = [c for c, v in b.rec.changes["clk"] if v == 1 and c > 1500 * div]
    return rises, [b.rec.level_at("dat", c - 1) for c in rises]


def test_pdm_clock_and_sample_period(div):
    b, prog = run_pdm([0x4000] * 12, div=div)    # 1.2 MHz at DIV 2, 2.4 MHz at DIV 1
    rises, bits = bitstream(b, div)
    per = [y - x for x, y in zip(rises, rises[1:])]
    assert all(p == 25 * div for p in per), sorted(set(per))                   # 2.4 MHz, no jitter
    ch = [(c, v) for c, v in b.rec.changes["clk"] if c > 1500 * div]
    highs = {c1 - c0 for (c0, v0), (c1, v1) in zip(ch, ch[1:]) if v0 == 1}
    assert highs == {11 * div}                                                 # 44 percent duty


@pytest.mark.parametrize("level", [0, 0x1000, 0x4000, 0x6000, 0x7FFF])
def test_pdm_density_follows_sample(level, div):
    n = 16
    b, prog = run_pdm([level] * n, div=div)
    rises, bits = bitstream(b, div)
    window = bits[50:50 * (n - 2)]                                       # skip the start-up
    density = sum(window) / len(window)
    assert abs(density - level / 32768) < 0.01, (density, level / 32768)


def test_pdm_decimator_rebuilds_a_ramp(div):
    samples = [int(0x7FFF * i / 20) for i in range(21)]
    b, prog = run_pdm(samples, ring=64, div=div)
    rises, bits = bitstream(b, div)
    # windowed average over one sample period (50 bits), 32768 scale
    out = [sum(bits[i * 50:(i + 1) * 50]) / 50 * 32768 for i in range(len(samples) - 1)]
    for i, o in enumerate(out):
        assert abs(o - samples[i]) < 32768 * 0.03, (i, o, samples[i])    # first-order, 50-bit window
