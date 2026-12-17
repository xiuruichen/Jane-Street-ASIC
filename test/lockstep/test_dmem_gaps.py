"""dmem_rings lockstep, biased toward the corners the uniform stream of test_dmem_lockstep rarely reaches.

Found by mutation testing (scripts/mutgen, run 49708191223): host DMEM read at the boundary address 512 and just
above it, ring sizes and bases at the 9/10-bit limits (255..257, 511, 512, base + size = 512), rings that wrap at the
size limit, many host ops per clk pair and rings reconfigured while full. Same model, same comparison as
test_dmem_lockstep (``run``); only the event distribution changes (extended SIZES, boundary addresses).
"""
import os

import pytest
from hypothesis import given, settings, strategies as st

import test_dmem_lockstep as base

# every size class the 10-bit size field and 9-bit pointers can take (swapped in for the duration of the test only)
GAP_SIZES = [0, 1, 2, 3, 4, 5, 8, 16, 33, 255, 256, 257, 300, 511, 512]

M32 = 0xFFFFFFFF
EDGE_ADDR = [0, 1, 2, 255, 256, 510, 511, 512, 513, 514, 599]

# op nibble: 5 dwr, 6 drd, 7 peek, 8 push, 9 pop, 10 set tx ring, 11 set rx ring, 12 commit, 13 flush, 14 chain, 15 result
OPS = [5, 6, 6, 6, 7, 8, 9, 10, 11, 11, 12, 13, 14, 15]


@st.composite
def ev(draw):
    a = draw(st.integers(0, 2**24 - 1))
    b = draw(st.integers(0, M32))
    ops = []
    for _ in range(2):
        op = draw(st.sampled_from(OPS))
        x = draw(st.integers(0, 0xFFF))
        ops.append(op | x << 4)
    c = ops[0] | ops[1] << 16
    # d % 600 (drd address) and d % 512 (dwr address) take the boundary values; d >> 8 picks the ring base
    d = draw(st.sampled_from(EDGE_ADDR)) + 600 * draw(st.integers(0, 3000))
    if draw(st.booleans()):
        d = (d & 0xFF) | draw(st.sampled_from([0, 1, 255, 256, 400, 500, 510, 511, 512, 513])) << 8
    return (a, b, c, d)


@pytest.mark.parametrize("n", [2, 3])
def test_dmem_gap_lockstep(n):
    @settings(max_examples=int(os.environ.get("DMEM_GAP_EXAMPLES", 300)), deadline=None, database=None)
    @given(st.lists(ev(), min_size=40, max_size=160), st.lists(st.sampled_from([2, 4]), min_size=n, max_size=n),
           st.tuples(st.sampled_from([1, 2, 3, 6]), st.sampled_from([1, 2, 3, 6])), st.integers(0, 2**31))
    def inner(events, depths, rates, seed):
        base.run(n, events, depths, rates, seed)

    saved = base.SIZES[:]
    base.SIZES[:] = GAP_SIZES
    try:
        inner()
    finally:
        base.SIZES[:] = saved
