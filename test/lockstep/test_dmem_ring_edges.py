"""Directed DMEM peek edges: the wrap at dmem_rings line 131 (`hi >= size_r`) and the head term at 127.

peek_wide: engine 0 ring of 512 words, head at 300 (300 commits), ring filled to capacity.
Clean-passing. It does not kill d44987d503 (the mutant is the rx_base slice index, see peek_base_bit8). hi = head + index is then 768..798,
so hi - size is 256..286: the 9-bit wrap result needs its 9th bit, an 8-bit truncation (9 -> 8 mutant) loses it.
peek_small: engine 0 ring of 5 words, head 3, ring full again after the wrap. Index 2 gives hi == size (5). The
`>=` -> `>` mutant then returns hi[8:0] (5) instead of 0. A 512 ring cannot show that case (512[8:0] == 0).
"""
import pytest

import test_dmem_deep as deep
import test_dmem_lockstep as base
import test_dmem_peek as pk

packed, prefix = deep.packed, deep.prefix
IDLE, ACTIVE = pk.IDLE, pk.ACTIVE


def peek_wide_events():
    n = 2
    tx, rx = [0, 0], [512, 511]
    bases = {(op, e): 0 for op in (10, 11) for e in range(n)}
    events = prefix(n, tx, rx, [None, None], bases)
    idle, active = pk.a_word(n, [IDLE] * n), pk.a_word(n, [ACTIVE] * n)
    events += [(active, 3 * k + 1, 0, 0) for k in range(1200)]        # engine 0 accepts about 400 words (one RX action per 3 clks)
    events += [(idle, 0, packed((12, 0)), 0) for _ in range(300)]     # commit 300: head 300, count about 100
    events += [(active, 5 * k + 7, 0, 0) for k in range(3000)]        # fill until the 512 ring is full
    for k in range(0, 512, 2):                                         # engine 0 peeks (k even); invalid ones (k >= rxc) are skipped by hp_ok
        events += [(idle, 0, packed((7, pk.peek_x(n, 0, k))), 0), (idle, 0, packed((15, 0)), 0)]
    events += [(idle, 0, packed((6, 0)), 0) for _ in range(4)]
    return events


def peek_small_events():
    n = 2
    tx, rx = [0, 0], [5, 0]
    bases = {(op, e): 0 for op in (10, 11) for e in range(n)}
    events = prefix(n, tx, rx, [None, None], bases)
    idle, active = pk.a_word(n, [IDLE] * n), pk.a_word(n, [ACTIVE] * n)
    events += [(active, 3 * k + 1, 0, 0) for k in range(30)]          # fill the 5-word ring
    events += [(idle, 0, packed((12, 0)), 0) for _ in range(3)]       # commit 3: head 3
    events += [(active, 5 * k + 7, 0, 0) for k in range(30)]          # refill: tail wraps
    for k in range(0, 5, 2):                                           # index 0, 2, 4 (hi 3, 5, 7)
        events += [(idle, 0, packed((7, pk.peek_x(n, 0, k))), 0), (idle, 0, packed((15, 0)), 0)]
    events += [(idle, 0, packed((6, 0)), 0) for _ in range(4)]
    return events


def test_dmem_peek_wide():
    base.run(2, peek_wide_events(), [4, 4], (2, 2), 7, peek_max=512)


def test_dmem_peek_small_wrap():
    base.run(2, peek_small_events(), [4, 4], (2, 2), 8, peek_max=512)


def peek_base_bit8_events():
    """Engine 0 ring base 256, engine 1 ring base 0 (both size 16). rx_base slices are 9 bits at host_e*9; the
    mutant slices host_e*8, so engine 1 peeks read base {e1[7:0], e0[8]} = 1 instead of 0."""
    n = 2
    tx, rx = [0, 0], [16, 16]
    bases = {(op, e): 0 for op in (10, 11) for e in range(n)}
    bases[(11, 0)] = 256
    events = prefix(n, tx, rx, [None, None], bases)
    idle, active = pk.a_word(n, [IDLE] * n), pk.a_word(n, [ACTIVE] * n)
    events += [(active, 3 * k + 1, 0, 0) for k in range(200)]          # both rings fill to 16
    events += [(idle, 0, packed((12, 1)), 0)]                          # commit engine 1
    for k in range(1, 16, 2):                                          # engine 1 peeks (k odd)
        events += [(idle, 0, packed((7, pk.peek_x(n, 1, k))), 0), (idle, 0, packed((15, 0)), 0)]
    events += [(idle, 0, packed((6, 0)), 0) for _ in range(4)]
    return events


def test_dmem_peek_base_bit8():
    base.run(2, peek_base_bit8_events(), [4, 4], (2, 2), 9, peek_max=512)
