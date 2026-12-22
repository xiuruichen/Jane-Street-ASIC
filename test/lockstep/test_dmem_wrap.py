"""Directed ring wrap: 511- and 512-word TX and RX rings filled, drained and wrapped, checked every clk against the model.

Why this exists: test_dmem_lockstep (short random event lists, rings reconfigured every few events) and test_dmem_deep
(random traffic after one prefix) almost never move a ring pointer through its wrap point. set_ring resets the pointers,
and random pops and pushes rarely fill a 511 or 512 word ring. Mutation run 50034317251 left the width and wrap constants
of dmem_rings `inc` (line 96) and the 511/512 boundaries of the address and count arithmetic (lines 122, 127, 131, 192,
212) alive. This test drives each ring from empty to full (overflow pushes included), then drains it while the other
ring keeps moving, so every pointer wraps at least once and the TX and RX counts reach their limits.

Scenarios (each engine count N = 2 and 3, same model and comparison as test_dmem_lockstep.run):
  ring    : all TX rings and RX rings sized 512 or 511, the host fills the TX rings past capacity (overflow),
            then engines drain TX and fill RX while the host pops RX, then the host reads DMEM back (drd).
  chain   : engine 0 chains its RX words into a FIFO-mode engine (TX size 0) while a TX ring read is in flight,
            so the chain room check (tx_room1 or tx_room2 by the in-flight read) is exercised at depth 4.
"""
import pytest

import test_dmem_deep as deep
import test_dmem_lockstep as base

SIZES = deep.SIZES
packed = deep.packed
prefix = deep.prefix

IDLE = 17     # rates (2, 2): r odd -> no engine RX push and no TX pop
ACTIVE = 0    # rates (2, 2): every clk an engine pushes its RX FIFO (when not full) and pops its TX FIFO


def a_word(n, per_engine):
    return sum(per_engine[e] << (8 * e) for e in range(n))


def ring_scenario(n):
    tx = [512 if e % 2 == 0 else 511 for e in range(n)]
    rx = [511 if e % 2 == 0 else 512 for e in range(n)]
    bases = {(op, e): 0 if e == 0 else 1 for op in (10, 11) for e in range(n)}
    events = prefix(n, tx, rx, [None] * n, bases)
    idle = a_word(n, [IDLE] * n)
    active = a_word(n, [ACTIVE] * n)
    # fill: 1400 host pushes, 1 per clk, round robin over engines (each TX ring overflows past its size)
    events += [(idle, 0, packed((8, k % n)), k + 1) for k in range(1400)]
    # drain: engines pop TX and push RX every clk; the host pops RX on every other clk and reads DMEM back
    for k in range(2600):
        if k % 2 == 0:
            ops = packed((9, (k // 2) % n))
        else:
            ops = packed((6, 0))
        events.append((active, 1000 * k + 7, ops, 3 * k + 1))
    # quiet tail: host reads DMEM back at the edges of both rings
    for k in range(64):
        events.append((idle, 0, packed((6, 0)), (k * 8) % 600))
    return events


def chain_scenario(n):
    dests = [1] + [None] * (n - 1)
    tx = [300] + [0] * (n - 1)
    rx = [257] + [256] * (n - 1)
    bases = {(op, e): 0 for op in (10, 11) for e in range(n)}
    events = prefix(n, tx, rx, dests, bases)
    # engine 0 RX words chain into engine 1 FIFO (TX size 0); engine 0 TX drains its ring every clk
    rates_ok = a_word(n, [ACTIVE] + [IDLE] * (n - 1))
    events += [(rates_ok, 97 * k + 3, packed((8, 0)), k + 5) for k in range(260)]
    events += [(rates_ok, 97 * k + 5, 0, k) for k in range(900)]
    return events


@pytest.mark.parametrize("n", [2, 3])
def test_dmem_wrap_ring(n):
    saved = base.SIZES[:]
    base.SIZES[:] = SIZES
    try:
        base.run(n, ring_scenario(n), [4] * n, (2, 2), 1)
    finally:
        base.SIZES[:] = saved


@pytest.mark.parametrize("n", [2, 3])
def test_dmem_wrap_chain(n):
    saved = base.SIZES[:]
    base.SIZES[:] = SIZES
    try:
        base.run(n, chain_scenario(n), [4] * n, (2, 2), 2)
    finally:
        base.SIZES[:] = saved
