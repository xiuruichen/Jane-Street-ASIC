# SPDX-FileCopyrightText: © 2026 Tiny Tapeout B.V.
# SPDX-License-Identifier: Apache-2.0
"""Gate-level pin replay of a real SPI boot (idea from codex's test/test_real.py on real-tt).

The golden model (sw/polyglot) drives the chip through its pins only: SPI host boots two engines, loads a UART
and an SPI-controller program, runs them, reads status back and re-programs an engine live. test/pin_boot/boot.py
--vectors writes the stimulus and the expected pin outputs per clk; this test replays them on the gate-level
netlist (GATES=yes) and compares uo_out, uio_out and uio_oe on every clk, which includes the MISO read-back.
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge

ROOT = Path(__file__).resolve().parent.parent


@cocotb.test()
async def spi_boot_pin_replay(dut):
    vec = Path(tempfile.mkdtemp()) / "vectors.hex"
    env = dict(os.environ, PYTHONPATH=str(ROOT / "sw"))
    subprocess.check_call([sys.executable, str(ROOT / "test/pin_boot/boot.py"), "--vectors", str(vec)],
                          cwd=ROOT, env=env)
    lines = vec.read_text().splitlines()
    assert int(lines[0]) == len(lines) - 1 >= 50000, lines[0]

    dut.ena.value = 1
    dut.ui_in.value = 64  # CS_n high
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    cocotb.start_soon(Clock(dut.clk, 16, unit="ns").start())
    await ClockCycles(dut.clk, 8)
    await FallingEdge(dut.clk)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 8)
    await FallingEdge(dut.clk)
    for i, row in enumerate(lines[1:]):
        ui, uo, bus, oe = bytes.fromhex(row)
        dut.ui_in.value = ui
        await FallingEdge(dut.clk)
        got = (int(dut.uo_out.value), int(dut.uio_out.value), int(dut.uio_oe.value))
        assert got == (uo, bus, oe), f"clk {i}: got {got} expected {(uo, bus, oe)}"
    dut._log.info(f"{len(lines) - 1} pin cycles match")
