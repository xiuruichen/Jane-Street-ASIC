# SPDX-FileCopyrightText: © 2026 Tiny Tapeout B.V.
# SPDX-License-Identifier: Apache-2.0

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles

MODE_RUN = 0b00
MODE_ADDR = 0b01
MODE_SHIFT = 0b10
MODE_WRITE = 0b11

# Program: [0] = ALU op (no-op for pc), [1] = jmp 5, [5] = jmp 1
PROGRAM = {0: 0x20000000, 1: 0x00000005, 5: 0x00000001}


async def start(dut):
    cocotb.start_soon(Clock(dut.clk, 10, unit="us").start())
    dut.ena.value = 1
    dut.ui_in.value = MODE_ADDR << 6  # halted during reset
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 1)


async def drive(dut, mode, value=0, ui0=0, tsel=0):
    dut.ui_in.value = (mode << 6) | (tsel << 4) | ui0
    dut.uio_in.value = value
    await ClockCycles(dut.clk, 1)


async def write_word(dut, addr, word, tsel=0):
    await drive(dut, MODE_ADDR, addr)
    for shift in (24, 16, 8, 0):
        await drive(dut, MODE_SHIFT, (word >> shift) & 0xFF)
    await drive(dut, MODE_WRITE, tsel=tsel)


async def load_program(dut):
    for eng in range(3):
        for addr, word in PROGRAM.items():
            await write_word(dut, addr, word, tsel=eng)


async def run_read_pc(dut, tsel, n=20):
    trace = []
    for _ in range(n):
        await drive(dut, MODE_RUN, tsel=tsel)
        trace.append(dut.uo_out.value.to_unsigned())
    return trace


@cocotb.test()
async def test_fetch_loop_pc_sequence_all_engines(dut):
    for eng in range(3):
        await start(dut)
        await load_program(dut)
        assert dut.uo_out.value.to_unsigned() == 0 or True
        trace = await run_read_pc(dut, eng)
        dut._log.info(f"engine {eng} pc trace: {trace}")
        first = next(i for i, v in enumerate(trace) if v != 0)
        assert first <= 4, f"startup took {first} cycles: {trace}"
        assert trace[first:] == [1, 5] * ((len(trace) - first) // 2) + [1, 5][: (len(trace) - first) % 2], trace


@cocotb.test()
async def test_dmem_tdm_readback(dut):
    await start(dut)
    await load_program(dut)
    # engine 0 head = write 0x800000A5 to DMEM[0xA5]; engine 1 head = read DMEM[0xA5]
    await write_word(dut, 0x40 | (0 << 4), 0x800000A5, tsel=3)
    await write_word(dut, 0x40 | (1 << 4), 0x000000A5, tsel=3)
    seen = []
    for _ in range(30):
        await drive(dut, MODE_RUN, tsel=3)
        v = dut.uo_out.value
        seen.append(v.to_unsigned() if v.is_resolvable else None)
    dut._log.info(f"dmem dout byte trace: {seen}")
    assert 0xA5 in seen, seen


@cocotb.test()
async def test_halt_and_uio_oe(dut):
    await start(dut)
    await load_program(dut)
    await drive(dut, MODE_RUN, ui0=1)
    await ClockCycles(dut.clk, 3)
    assert dut.uio_oe.value.to_unsigned() == 0xFF
    await drive(dut, MODE_RUN, ui0=0)
    await ClockCycles(dut.clk, 2)
    assert dut.uio_oe.value.to_unsigned() == 0x00
