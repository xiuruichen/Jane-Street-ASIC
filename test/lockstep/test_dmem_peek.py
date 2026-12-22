"""Directed peek sweep past index 255 (dmem_rings lines 127, 131) and chain-to-FIFO at depth 1 (line 170).

Peek (SPI RX_POP lookahead) reads rx ring word host_a = index, ring head rxh_q + index, wrapped at size.
test_dmem_lockstep draws the index as x % 6, so indexes above 5 never reach the wrap arithmetic at 127/131.

peek_sweep: RX ring of engine 0 size 512 base 0, 400 words pushed, 300 head commits (rxh moves to 300), 200 more
pushed (tail wraps past 512), then every index 0..299 peeked (even index -> engine 0, odd -> engine 1 with the
511-size ring). Index 212 on engine 0 puts rxh + index exactly at the size (hi == size_r), the 131 boundary.

chain_fifo1: engine 1 TX ring (size 8) has words and an in-flight landing read; set_ring to size 0 (FIFO mode)
lands `delay` clks later while engine 0 RX words chain into engine 1 with fifo depth 1. The chain room check
(line 170) then takes the tx_room2 (in-flight) branch only when the read and the FIFO-mode switch line up.
The sweep over delay covers every alignment in the window.
"""
import pytest

import test_dmem_deep as deep
import test_dmem_lockstep as base

packed, prefix, find_x = deep.packed, deep.prefix, deep.find_x
SIZES = deep.SIZES
IDLE = 17     # rates (2, 2): no engine RX push and no TX pop
ACTIVE = 0    # rates (2, 2): every clk an engine pushes RX and pops TX


def a_word(n, per_engine):
    return sum(per_engine[e] << (8 * e) for e in range(n))


def peek_x(n, e, k):
    """Operand x for a peek of index k on engine e with peek_max = 512 (x % 512 == k, x % n == e)."""
    x = k if k % n == e else k + 512
    assert x % n == e and x % 512 == k
    return x


def peek_sweep():
    n = 2
    tx = [0, 0]
    rx = [512, 511]
    bases = {(op, e): 0 for op in (10, 11) for e in range(n)}
    events = prefix(n, tx, rx, [None, None], bases)
    idle, active = a_word(n, [IDLE] * n), a_word(n, [ACTIVE] * n)
    events += [(active, 3 * k + 1, 0, 0) for k in range(400)]          # fill 400 words (both rings)
    events += [(idle, 0, packed((12, 0)), 0) for _ in range(300)]                   # commit 300 head words on e0 (one per op slot per event)
    events += [(active, 5 * k + 7, 0, 0) for k in range(200)]                     # 200 more, tail wraps
    for k in range(300):                                                            # peeks 0..299, each result drained
        events += [(idle, 0, packed((7, peek_x(n, k % n, k))), 0), (idle, 0, packed((15, 0)), 0)]
    events += [(idle, 0, packed((6, 0)), 0) for _ in range(4)]
    return events


def chain_fifo1(delay, src=1):
    """src: engine whose TX ring is read in flight (1: set to FIFO mode on engine 1; 0: engine 0 ring, engine 1 stays FIFO)."""
    n = 2
    tx = [0, 8] if src == 1 else [512, 0]
    rx = [0, 0]
    dests = [1, None]
    bases = {(op, e): 0 for op in (10, 11) for e in range(n)}
    events = prefix(n, tx, rx, dests, bases)
    idle, active = a_word(n, [IDLE] * n), a_word(n, [ACTIVE] * n)
    x_push1 = src
    events += [(idle, 0, packed((8, x_push1)), k + 1) for k in range(8 if src == 1 else 300)]  # words into the ring engine TX
    events += [(active, 7 * k + 1, 0, 0) for k in range(2)]                         # reads start (in flight)
    events += [(active, 11 * k + 3, 0, 0) for k in range(delay)]
    if src == 1:
        zero = find_x(n, 10, 1, lambda x: (x >> 3) % len(SIZES) == 0)
        events += [(active, 13, packed((10, zero)), 0)]                             # engine 1 -> FIFO mode
    events += [(active, 17 * k + 5, 0, 0) for k in range(60 if src == 1 else 400)]                       # chain words, depth-1 FIFO
    return events


@pytest.mark.parametrize("n", [2])
def test_dmem_peek_sweep(n):
    base.run(n, peek_sweep(), [4] * n, (2, 2), 3, peek_max=512)


@pytest.mark.parametrize("delay", list(range(0, 12)))
def test_dmem_chain_fifo1(delay):
    base.run(2, chain_fifo1(delay), [4, 1], (2, 2), 4)


@pytest.mark.parametrize("delay", list(range(0, 4)))
def test_dmem_chain_fifo1_src(delay):
    base.run(2, chain_fifo1(delay, src=0), [4, 1], (2, 2), 5)
