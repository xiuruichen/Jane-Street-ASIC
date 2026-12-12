"""Test options. ``--div-min N`` clamps every engine divider period to at least N clks (the
pipelined-fetch clock fallback, ISA divider minimum 2). A test-side patch of
``Divider.period``; the model itself is unchanged. Only chips at the real 60 MHz clock are
clamped: scaled-clock tests (``f_clk`` below 60 MHz) deliberately run firmware that has a real
divider of 60 or more at a divider of 1, which the fallback does not affect."""
import pytest

_CUR = {"f_clk": 60_000_000}


def pytest_addoption(parser):
    parser.addoption("--div-min", type=int, default=1,
                     help="clamp every engine divider period to at least this many clks")


@pytest.fixture(autouse=True)
def _div_min(request, monkeypatch):
    n = request.config.getoption("--div-min")
    if n > 1:
        from polyglot.chip import Chip
        from polyglot.divider import Divider
        init = Chip.__init__

        def chip_init(self, *a, **kw):
            init(self, *a, **kw)
            _CUR["f_clk"] = getattr(self, "f_clk", None) or kw.get("f_clk", 60_000_000)

        _CUR["f_clk"] = 60_000_000
        monkeypatch.setattr(Chip, "__init__", chip_init)
        monkeypatch.setattr(Divider, "period", property(
            lambda self: max(self.int_part * 256 + self.frac,
                             256 * n if _CUR["f_clk"] >= 60_000_000 else 256)))
    yield
