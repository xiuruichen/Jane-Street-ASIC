"""Chip-level lockstep for the DMEM rings, chaining and the host request path (engine-coder lane, ring integration).

Same method as test_line_chip.py: the golden ``Chip`` is driven through ``SpiHost`` (config, TX pushes, RX pops, DMEM
reads/writes all go over the real SPI path), the pin stream and the model's per-clk snapshot are recorded, then replayed
into the whole RTL chip. Compared every clk: the engine keys (FIFO fill counts and head words, pc, pins ...) and the ring
keys (slot, ring base/size/head/tail/count, rx_dest, slot priority, host_unf, hostq_ovf, host_ovf), plus the SPI MISO
stream, which carries every DMEM word and ring pop the host reads.
"""
import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_line_chip as t
from polyglot.asm import assemble

SINK = """.config { div=1 }
l:  pull block
    out x, 32
    jmp l
"""

# capture: one input word per 32 bits, pins sampled every tick
CAP = """.config { div=6 in_base=0 autopush=true push_thresh=32 fifo_depth=4 }
l:  in pins, 8
    jmp l
"""


def run(h, tap, clks, seed=1, min_clks=100):
    h.idle(clks)
    t.go(tap, seed, min_clks)


def test_tx_ring_push_reaches_the_engine():
    p = assemble(SINK)
    tap, h = t.bench()
    h.configure(0, p.config)
    h.load_program(0, p.words)
    h.set_ring(0, "tx", 0, 64)
    h.ctrl(run=1)
    h.tx_push(0, [1, 2, 3])
    run(h, tap, 200)


def test_tx_ring_wraps_and_overflows():
    p = assemble(""".config { div=40 }
l:  pull block
    out x, 32
    jmp l
""")
    tap, h = t.bench()
    h.configure(0, p.config)
    h.load_program(0, p.words)
    h.set_ring(0, "tx", 100, 5)
    h.ctrl(run=1)
    for i in range(14):
        h.tx_push(0, [0x1000 + i])
        h.idle(30)
    run(h, tap, 2500, min_clks=1000)


def test_dmem_host_read_write_and_out_of_range():
    tap, h = t.bench()
    h.write_dmem(0, [0xDEADBEEF, 1, 2, 3])
    h.write_dmem(511, [0xAAAA5555])
    assert h.read_dmem(0, 4) == [0xDEADBEEF, 1, 2, 3]
    assert h.read_dmem(511, 1) == [0xAAAA5555]
    h.read_dmem(600, 1)  # outside DMEM: one result word 0
    run(h, tap, 50)


def test_rx_ring_capture_and_host_pop():
    p = assemble(CAP)
    tap, h = t.bench(drive=lambda c: (0, (c * 37 + 11) & 0xFF))
    h.configure(0, p.config)
    h.load_program(0, p.words)
    h.set_ring(0, "rx", 16, 8)
    h.ctrl(run=1)
    h.idle(3000)
    h.ctrl(halt=1)
    h.idle(20)
    h.rx_pop(0, 6)
    run(h, tap, 50)


def test_rx_fifo_mode_pop_has_no_ring():
    p = assemble(CAP)
    tap, h = t.bench(drive=lambda c: (0, (c * 29 + 3) & 0xFF))
    h.configure(0, p.config)
    h.load_program(0, p.words)
    h.ctrl(run=1)
    h.idle(1500)
    h.ctrl(halt=1)
    h.idle(20)
    h.rx_pop(0, 3)
    run(h, tap, 50)


def test_chain_to_other_engine_fifo_and_ring():
    cap = assemble(CAP)
    snk = assemble(SINK)
    for ring in (False, True):
        tap, h = t.bench(drive=lambda c: (0, (c * 53 + 7) & 0xFF))
        h.configure(0, cap.config)
        h.configure(1, snk.config)
        h.load_program(0, cap.words)
        h.load_program(1, snk.words)
        h.set_rx_dest(0, 1)
        if ring:
            h.set_ring(1, "tx", 32, 6)
        h.ctrl(run=3)
        run(h, tap, 2500, seed=2 + ring, min_clks=1000)


def test_restart_flushes_tx_ring_keeps_rx_ring():
    p = assemble(SINK)
    tap, h = t.bench()
    h.configure(0, p.config)
    h.load_program(0, p.words)
    h.set_ring(0, "tx", 0, 16)
    h.set_ring(0, "rx", 64, 4)
    h.tx_push(0, [7, 8, 9, 10, 11])
    h.ctrl(restart=1)
    h.idle(60)
    h.ctrl(run=1)
    run(h, tap, 300)


def test_ring_reconfigure_resets_pointers_and_rejects_while_running():
    p = assemble(SINK)
    tap, h = t.bench()
    h.configure(0, p.config)
    h.load_program(0, p.words)
    h.set_ring(0, "tx", 0, 16)
    h.tx_push(0, [1, 2, 3])
    h.set_ring(0, "tx", 8, 4)   # reset
    h.ctrl(run=1)
    h.idle(100)
    h.write_reg(0x158, 0)  # a size write while running: wr_err in both
    run(h, tap, 200)


@pytest.mark.parametrize("seed", range(8))
def test_random_host_traffic(seed):
    rnd = random.Random(seed)
    cap = assemble(CAP)
    snk = assemble(SINK)
    tap, h = t.bench(drive=lambda c: (0, (c * 31 + seed) & 0xFF))
    h.configure(0, cap.config)
    h.configure(1, snk.config)
    h.load_program(0, cap.words)
    h.load_program(1, snk.words)
    if rnd.random() < 0.5:
        h.set_ring(0, "rx", rnd.choice([0, 40, 100]), rnd.choice([3, 8, 20]))
    if rnd.random() < 0.5:
        h.set_ring(1, "tx", rnd.choice([200, 300]), rnd.choice([2, 5, 16]))
    if rnd.random() < 0.4:
        h.set_rx_dest(0, 1)
    h.ctrl(run=3)
    for _ in range(25):
        op = rnd.choice(["push", "push", "dmem_w", "dmem_r", "pop", "idle"])
        if op == "push":
            h.tx_push(1, [rnd.getrandbits(32) for _ in range(rnd.randint(1, 4))])
        elif op == "dmem_w":
            h.write_dmem(rnd.randint(0, 500), [rnd.getrandbits(32) for _ in range(rnd.randint(1, 3))])
        elif op == "dmem_r":
            h.read_dmem(rnd.randint(0, 511), rnd.randint(1, 3))
        elif op == "pop":
            h.rx_pop(0, rnd.randint(1, 3))
        else:
            h.idle(rnd.randint(1, 300))
    run(h, tap, 100, seed=seed, min_clks=200)
