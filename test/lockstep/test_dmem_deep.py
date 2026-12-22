"""dmem_rings lockstep with long traffic through large rings and rings chained into FIFO-mode neighbours.

Found by mutation testing (scripts/mutgen, run 49886633265): the uniform stream of test_dmem_lockstep and the boundary
stream of test_dmem_gaps never move a ring pointer past 255 or a count past 511 (event lists of at most 160 events,
rings reconfigured every few events), and almost never put a chain-to-FIFO word on the clk where another ring's
landing read is in flight. This test configures the rings once in a prefix (sizes up to 512, tx size 0 = FIFO mode for
some engines, chain destinations) and then runs 400 to 700 events of push/pop/peek/commit/host-memory traffic, with a
slow TX drain (rings fill and wrap) or a fast one. Same model and comparison as test_dmem_lockstep (``run``).
"""
import os
import random

import pytest
from hypothesis import given, settings, strategies as st

import test_dmem_lockstep as base

SIZES = [0, 1, 2, 3, 4, 5, 8, 16, 33, 255, 256, 257, 300, 511, 512]
M32 = 0xFFFFFFFF
EDGE_ADDR = [0, 1, 255, 256, 510, 511, 512, 513, 514, 599]


def find_x(n, op, e, pred=lambda x: True):
    """A 12-bit operand x of ``op`` with x % n == e (the engine the model picks) and pred(x)."""
    for x in range(4096):
        if x % n == e and pred(x):
            return x
    return None   # e.g. dest 0xF (x & 3 == 0) cannot name an odd engine when n is even: that engine keeps the default


def packed(*ops):
    """Two (op, x) pairs packed the way test_dmem_lockstep.run unpacks ``c`` (a second pair defaults to a no-op)."""
    pairs = list(ops) + [(0, 0)] * (2 - len(ops))
    return (pairs[0][0] | pairs[0][1] << 4) | ((pairs[1][0] | pairs[1][1] << 4) << 16)


def prefix(n, tx_sizes, rx_sizes, dests, bases):
    events = []
    for e in range(n):
        for op, sizes in ((10, tx_sizes), (11, rx_sizes)):
            idx = SIZES.index(sizes[e])
            x = find_x(n, op, e, lambda x, idx=idx: (x >> 3) % len(SIZES) == idx)
            base_ = bases[(op, e)] % (513 - sizes[e]) if sizes[e] else bases[(op, e)] % 512
            events.append((0, 0, packed((op, x)), base_ << 8))
        dest = dests[e]
        if dest is None:
            x = find_x(n, 14, e, lambda x: (x & 3) == 0)
        else:
            k = (dest - e - 1) % n
            x = find_x(n, 14, e, lambda x, k=k: (x & 3) != 0 and (x >> 2) % (n - 1) == k)
        if x is not None:
            events.append((0, 0, packed((14, x)), 0))
    return events


OPS = [8, 8, 8, 9, 9, 7, 6, 5, 12, 12, 15]


def body_events(seed, count):
    """``count`` random events (traffic ops only: no ring reconfiguration), from one seed so Hypothesis draws a few
    integers instead of thousands of values (its health check rejects inputs that large)."""
    r = random.Random(seed)
    out = []
    for _ in range(count):
        ops = [(r.choice(OPS), r.randrange(0x1000)) for _ in range(2)]
        out.append((r.randrange(2**24), r.randrange(2**32), packed(*ops), r.choice(EDGE_ADDR) + 600 * r.randrange(3000)))
    return out


@pytest.mark.parametrize("n", [2, 3])
def test_dmem_deep_lockstep(n):
    big = st.sampled_from([255, 256, 257, 300, 511, 512])
    any_size = st.sampled_from(SIZES)

    @settings(max_examples=int(os.environ.get("DMEM_DEEP_EXAMPLES", 12)), deadline=None, database=None)
    @given(st.lists(big, min_size=n, max_size=n), st.lists(big, min_size=n, max_size=n),
           st.lists(any_size, min_size=n, max_size=n),
           st.lists(st.one_of(st.none(), st.integers(0, n - 1)), min_size=n, max_size=n),
           st.lists(st.integers(0, 511), min_size=2 * n, max_size=2 * n),
           st.integers(0, 2**31), st.integers(420, 700),
           st.lists(st.sampled_from([2, 4]), min_size=n, max_size=n),
           st.tuples(st.sampled_from([1, 2, 3]), st.sampled_from([2, 3, 6, 9])), st.integers(0, 2**31),
           st.lists(st.booleans(), min_size=n, max_size=n))
    def inner(tx_big, rx_big, tx_any, dests, bases, body_seed, body_len, depths, rates, seed, fifo_mode):
        # engines flagged fifo_mode keep tx size 0 (chain words go to their TX FIFO), others a big or arbitrary ring
        tx = [0 if fifo_mode[e] else (tx_big[e] if e % 2 == 0 else tx_any[e]) for e in range(n)]
        dest = [None if d is None or d == e else d for e, d in enumerate(dests)]
        bs = {(op, e): bases[2 * e + (op == 11)] for e in range(n) for op in (10, 11)}
        events = prefix(n, tx, rx_big, dest, bs) + body_events(body_seed, body_len)
        base.run(n, events, depths, rates, seed)

    saved = base.SIZES[:]
    base.SIZES[:] = SIZES
    try:
        inner()
    finally:
        base.SIZES[:] = saved
