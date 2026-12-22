"""N=3 chain into a FIFO-mode engine while the previous engine's TX read lands (dmem_rings line 170, rdp_e_q == dj).

Engine 1 reads its TX ring in its slot (slot 1); the read lands in slot 2. Engine 2 chains its RX words to engine 0
(FIFO mode, depth 1) in slot 2. The landing belongs to engine 1, not to the target, so the room is tx_room1 (len < depth).
With the comparison inverted (rdp_e_q != dj) the room becomes tx_room2 (len + 1 < depth) and the chain is refused.
Depth 1 and an empty FIFO are the case that separates the two: len 0 is room1 true, room2 false.
"""
import pytest

import test_dmem_deep as deep
import test_dmem_lockstep as base

packed = deep.packed
IDLE = 17     # rates (2, 2): no push, no pop
ACTIVE = 0    # rates (2, 2): push and pop every clk


def a_word(n, per_engine):
    return sum(per_engine[e] << (8 * e) for e in range(n))


def chain_n3_events(cycles):
    n = 3
    tx, rx = [0, 8, 0], [0, 0, 0]
    dests = [None, None, 0]
    bases = {(op, e): 0 for op in (10, 11) for e in range(n)}
    events = deep.prefix(n, tx, rx, dests, bases)
    idle, active = a_word(n, [IDLE] * n), a_word(n, [ACTIVE] * n)
    events += [(idle, 0, packed((8, 1)), k + 1) for k in range(8)]   # 8 words into the engine 1 TX ring
    events += [(active, 7 * k + 1, 0, 0) for k in range(cycles)]
    return events


@pytest.mark.parametrize("cycles", [60, 90])
def test_dmem_chain_n3_fifo1(cycles):
    base.run(3, chain_n3_events(cycles), [1, 4, 4], (2, 2), 6)
