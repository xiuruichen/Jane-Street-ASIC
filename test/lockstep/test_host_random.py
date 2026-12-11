"""Random SPI command streams (Hypothesis, 300 examples) replayed into the host-interface RTL and the model."""
import atexit
import sys
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parent / "host"))
import hostlib as hl  # noqa: E402

from polyglot import regmap as rm  # noqa: E402

atexit.register(hl.close_all)

OFFS = sorted(rm.E_REGS.values()) + [0x8C, 0x90, 0xFC]
GOFFS = [0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C, 0x20, 0x7C]
EDGE = [0, 1, 2, 3, 4, 5, 15, 16, 17, 31, 32, 33, 63, 64, 255, 256, 511, 512, 513, 0x7FF, 0x800, 0xFFFF,
        0x10000, 0x03000FF0, 0x00202003, 0x0000FF00, 0x33F, 0xFFFFFFFF, 0x80000000]
word = st.one_of(st.sampled_from(EDGE), st.integers(0, 2**32 - 1))
eng = st.sampled_from([0, 1, 2, 3, 7, 255])


@st.composite
def addr(draw):
    blk = draw(st.sampled_from([0, 1, 1, 1, 2, 2, 2, 3, 4, 15]))
    hi = draw(st.sampled_from([0, 0, 0, 0, 0, 1, 8]))
    off = draw(st.sampled_from(GOFFS if blk == 0 else OFFS))
    return hi << 12 | blk << 8 | off | draw(st.sampled_from([0, 0, 0, 1, 3]))


words = st.lists(word, min_size=1, max_size=3)
cmd = st.one_of(
    st.tuples(st.just("wreg"), addr(), words),
    st.tuples(st.just("wreg"), addr(), words),
    st.tuples(st.just("rreg"), addr(), st.integers(1, 3)),
    st.tuples(st.just("wimem"), eng, st.sampled_from([0, 1, 254, 255]), words),
    st.tuples(st.just("wdmem"), st.sampled_from([0, 5, 510, 511, 512, 0xFFFF]), words),
    st.tuples(st.just("rdmem"), st.sampled_from([0, 5, 510, 511, 512, 0xFFFF]), st.integers(1, 3)),
    st.tuples(st.just("push"), eng, words),
    st.tuples(st.just("rxpop"), eng, st.integers(1, 3)),
    st.tuples(st.just("status")),
    st.tuples(st.just("exec"), eng, word),
    st.tuples(st.just("ctrl"), st.integers(0, 255), st.integers(0, 255), st.integers(0, 255), st.integers(0, 255)),
    st.tuples(st.just("abort"), st.lists(st.integers(0, 12), min_size=0, max_size=6), st.integers(0, 7)),
    st.tuples(st.just("raw"), st.lists(st.integers(0, 12), min_size=1, max_size=4), st.integers(0, 40)),
    st.tuples(st.just("idle"), st.integers(1, 20)),
)


@pytest.mark.parametrize("n", [2, 3])
@settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow], database=None)
@given(cmds=st.lists(cmd, min_size=1, max_size=6), seed=st.integers(1, 1000), div=st.sampled_from([4, 4, 6, 8]))
def test_random_streams(n, cmds, seed, div):
    if n == 3 and seed % 4:
        return    # N=3 gets a quarter of the examples (parameter check, not the baseline)
    s = hl.Session(n=n, sck_div=div, seed=seed, p_irq=0.003, p_flag=0.003, p_rx=0.01)
    for c in cmds:
        s.run(c)
    s.host.read_reg(0x100, 2)
    s.host.status()
    s.finish(hl.rtl_for(n), f"seed={seed}")
