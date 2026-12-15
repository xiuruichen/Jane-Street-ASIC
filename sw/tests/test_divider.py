import pytest

from polyglot.divider import Divider


def ticks(d, n, resync_at=()):
    return [d.step(i in resync_at) for i in range(n)]


def test_integer_div():
    d = Divider(5, 0)
    t = ticks(d, 20)
    assert [i for i, x in enumerate(t) if x] == [4, 9, 14, 19]


def test_fractional_mean():
    # UART 115200 at 60 MHz: 520.8333 -> 520 + 213/256
    d = Divider(520, 213)
    n = 10**6
    idx = [i for i, x in enumerate(ticks(d, n)) if x]
    mean = (idx[-1] - idx[0]) / (len(idx) - 1)
    ideal = 60e6 / 115200
    assert abs(mean - ideal) / ideal < 1e-4
    assert abs(mean - (520 * 256 + 213) / 256) < 1e-3


def test_zero_and_sub1_tick_every_clk():
    for ip, fr in [(0, 0), (0, 255), (1, 0)]:
        d = Divider(ip, fr)
        assert all(ticks(d, 50)), (ip, fr)


def test_resync_sets_half_period():
    d = Divider(10, 0)
    for _ in range(3):
        d.step(False)
    # resync replaces accumulate on its clk: no tick, acc = (period >> 1) + 128
    # (hand: period = 2560, 2560 >> 1 = 1280, + 128 = 1408)
    assert d.step(True) is False
    assert d.acc == 1408
    # hand: 1408 + 256k >= 2560 first holds at k = 5 (k = 4 gives 2432), ceil((10-1)/2) = 5
    t = [d.step(False) for _ in range(5)]
    assert t == [False] * 4 + [True]


@pytest.mark.parametrize("p_clks, first_tick", [(2, 1), (3, 1), (4, 2), (5, 2), (6, 3), (7, 3), (10, 5), (11, 5)])
def test_resync_tick_lands_ceil_p_minus_1_over_2_clks_after_the_edge(p_clks, first_tick):
    """Hand: after the edge clk acc = 128*P + 128; each clk adds 256; the first tick is the first k with
    128*P + 128 + 256*k >= 256*P, i.e. k >= (P-1)/2. P = 3 -> 1, P = 4 -> 2 (1.5 rounds up), P = 5 -> 2."""
    d = Divider(p_clks, 0)
    for _ in range(7):
        d.step(False)
    assert d.step(True) is False
    t = [d.step(False) for _ in range(first_tick + 1)]
    assert t == [False] * (first_tick - 1) + [True, False]


def test_resync_period_at_most_256_clears_the_accumulator():
    # period <= 256 acts as 256: acc = 0, so the next clk (acc = 256 >= 256) ticks, as every clk does
    for ip, fr in [(0, 0), (0, 255), (1, 0)]:
        d = Divider(ip, fr)
        for _ in range(4):
            d.step(False)
        assert d.step(True) is False and d.acc == 0
        assert d.step(False) is True


def test_resync_period_just_above_256_keeps_acc_below_period():
    # hand: period 257 -> (257 >> 1) + 128 = 128 + 128 = 256 < 257; the next clk reaches 512 >= 257 and ticks
    d = Divider(1, 1)
    assert d.step(True) is False and d.acc == 256
    assert d.step(False) is True and d.acc == 512 - 257


def test_resync_clk_never_ticks():
    d = Divider(0, 0)  # would tick every clk
    assert d.step(True) is False
    assert d.step(False) is True


def test_reset_first_tick_after_ceil():
    d = Divider(3, 1)  # period 769 -> ceil(769/256)=4
    assert ticks(d, 4) == [False] * 3 + [True]


def test_setters_isa_widths():
    d = Divider()
    d.set_int(520)
    d.set_frac(255)
    assert d.period == 520 * 256 + 255
    d.set_frac(213)
    assert d.period == 520 * 256 + 213
    d.set_int(0xFFFF)
    d.set_frac(255)
    assert d.period == 0xFFFF * 256 + 255
    with pytest.raises(ValueError):
        d.set_int(0x10000)
    with pytest.raises(ValueError):
        d.set_frac(0x100)


def test_setters_keep_acc_then_tick_every_clk():
    d = Divider(100, 0)
    for _ in range(99):
        assert d.step() is False
    d.set_int(2)  # acc=99*256 >= new period 512
    t = ticks(d, 120)
    assert all(t[:98]) and not t[-1] and d.acc < d.period
