"""Chip-level lockstep: the paths of the LINE port and the DMEM rings that the other directed tests only drive on one
engine (coverage ratchet). Every scenario runs with the transmitter on engine 0 and on engine 1.

Same method and bench as test_line_chip.py: golden ``Chip`` driven through ``SpiHost``, replayed clk by clk.
"""
import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness
import test_line_chip as t
from polyglot import gen_hw
from polyglot.crc import CRC16_USB, CRC32_ETH


def seen_both(*keys):
    """The scenario really moved these keys in the RTL (SEEN is filled by the replay)."""
    impl = gen_hw.dbg_implemented(2)
    for k in keys:
        assert k in impl, k
        assert len(harness.SEEN[k]) >= 2, f"{k} never changed"


def start(tap, h, tx, p_tx, p_rx, feed):
    for e, (words, cfg) in ((tx, p_tx), (1 - tx, p_rx)):
        h.configure(e, cfg)
        h.load_program(e, words)
    h.ctrl(run=3)
    t.feed(h, tap, tx, feed)


@pytest.mark.parametrize("tx", [0, 1])
def test_manchester_pair_bank_b_and_force(tx):
    """Manchester transmitter with stuffing, CRC bank B, EMIT and a queued force; the other engine decodes the
    loopback in Manchester mode."""
    p_tx = t.prog("""
        .config { out_base=14 out_count=1 set_base=14 set_count=1 div=40 }
        set pins, 1
        set pindirs, 1
        cfg coder_tx mode=manch idle en stuff=5
        cfg crc_ctl bank=1
        crc reset
        crc enable
        pull block
        out line, 32
        crc disable
        nop [31]
        nop [31]
        crc emit
        cfg line_force en p
        nop [31]
        nop [31]
        nop [31]
        cfg line_force 0
        cfg crc_ctl bank=0
        irq set 0
    end: jmp end
    """, crc_a=CRC32_ETH, crc_b=CRC16_USB)
    p_rx = t.prog("""
        .config { in_base=14 div=40 }
        cfg coder_rx mode=manch idle en stuff=5
    l:  in line, 8
        push noblock
        jmp l
    """)
    tap, h = t.bench()
    start(tap, h, tx, p_tx, p_rx, [0xFFF0FFFF])
    h.idle(8000)
    t.go(tap, 21 + tx, 1000)
    r = 1 - tx
    seen_both(f"e{tx}_crc_bank", f"e{tx}_crc_pend", f"e{tx}_force_active", f"e{tx}_force_pending",
              f"e{tx}_force_imm", f"e{tx}_tx_state_1", f"e{tx}_tx_state_4", f"e{r}_rx_state_2", f"e{r}_rx_state_3")


@pytest.mark.parametrize("rx", [0, 1])
def test_rx_error_flags(rx):
    """Independent noise on both receiver wires: both-high slots (line error) and both-low slots, then a stuck-at-1
    NRZ line for the stuff error. The program has no IN LINE, so the line buffer overflows."""
    rng = random.Random(5)
    level = {"p": 0, "n": 1}
    stuck = []

    def drive(k):
        if stuck:
            return 1, 0
        for w in level:
            level[w] ^= rng.getrandbits(3) == 0
        return level["p"] | level["n"] << 1, 0

    p_rx = t.prog("""
        .config { in_base=8 div=8 }
        cfg coder_rx mode=manch diff en
        nop [31]
        nop [31]
        nop [31]
        nop [31]
        set x, 6
    l:  nop [31]
        jmp x--, l
        cfg coder_rx mode=nrz en stuff=5
    end: jmp end
    """)
    p_idle = t.prog(".config { div=1 }\nend: jmp end\n")
    tap, h = t.bench(drive=drive)
    start(tap, h, 1 - rx, p_idle, p_rx, [])
    h.idle(2400)
    stuck.append(1)
    h.idle(600)
    t.go(tap, 31 + rx, 1000)
    seen_both(f"e{rx}_flags_line_err", f"e{rx}_flags_line_ovf", f"e{rx}_flags_stuff_err")


@pytest.mark.parametrize("e", [0, 1])
def test_tx_and_rx_ring_on_one_engine_and_back_chain(e):
    """Bursts of two pulls and two pushes with both rings on: RX and TX ring actions compete for its slot. Its RX side is then chained
    to the other engine."""
    words, cfg = t.prog("""
        .config { div=1 }
    l:  pull block
        pull block
        push block
        push block
        jmp l
    """)
    tap, h = t.bench()
    for k in (0, 1):
        h.configure(k, cfg)
        h.load_program(k, words)
    h.set_ring(e, "tx", 8, 16)
    h.set_ring(e, "rx", 64, 32)
    h.tx_push(e, [0x100 + i for i in range(14)])
    h.idle(20)
    h.ctrl(run=1 << e)
    h.idle(400)
    h.rx_pop(e, 5)
    h.ctrl(halt=1 << e)
    h.idle(20)
    h.set_rx_dest(e, 1 - e)
    h.ctrl(run=1 << e)
    h.tx_push(e, [0x200, 0x201, 0x202])
    h.idle(200)
    t.go(tap, 41 + e, 1000)
    seen_both(f"rings_{e}_1_0", f"rings_{e}_1_1", f"rings_{e}_1_2", f"rings_{e}_1_3", f"rings_{e}_1_4",
              f"rx_dest_{e}", f"slot_prio_{e}")


@pytest.mark.parametrize("e", [0, 1])
def test_fifo_pop_with_full_result_queue(e):
    """Back-door RX pops that nobody reads: the result queue (depth 2) fills, the third pop leaves its word in the
    FIFO and sets hostq_ovf."""
    words, cfg = t.prog(".config { div=1 }\nl: push block\n   jmp l\n")
    idle, icfg = t.prog(".config { div=1 }\nend: jmp end\n")
    progs, cfgs = ([words, idle], [cfg, icfg]) if e == 0 else ([idle, words], [icfg, cfg])
    pops = tuple((60 + 20 * k, e, "pop", 0) for k in range(4))
    harness.run_lockstep(progs, cfgs, harness.Stimulus(fifo_events=pops), 160)
    seen_both("hostq_ovf")
