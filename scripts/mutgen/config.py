"""Mutation campaign configuration: which modules are mutated and how a mutant is checked.

To add a module (for example the engine after R4), add its name to ENABLED. Its entry is already below.

Stages run cheapest first and stop at the first kill. A mutant survives only if every stage passes.
Stage kinds:
  pytest : build (make, a build failure marks the mutant invalid), then pytest; a kill is a failed or errored test
           (parsed from the pytest summary, not from the exit status: the lockstep conftest can exit 1 on a
           coverage gap alone) or a timeout (counted as killed, flagged "timeout").
  unit   : the self-checking Verilator testbench in test/unit; a kill is a missing PASS line or a non-zero exit.
  sby    : a SymbiYosys task in formal/; a kill is "DONE (FAIL", a proof that passes is a survive, anything else
           (timeout, tool error) is inconclusive and counts as a survivor, never as a kill.
"""
from __future__ import annotations

CODER_TESTS = ["test/lockstep/test_crc_lockstep.py", "test/lockstep/test_crc_vectors.py",
               "test/lockstep/test_coder_lockstep.py", "test/lockstep/test_coder_vectors.py",
               "test/lockstep/test_coder_gaps.py"]
CHIP_TESTS = ["test/lockstep/test_jmp_lockstep.py", "test/lockstep/test_r3_lockstep.py",
              "test/lockstep/test_keys.py"]

CHIP_FULL_TESTS = CHIP_TESTS + ["test/lockstep/test_r4_lockstep.py", "test/lockstep/test_hooks_lockstep.py"]
HOST_TESTS = ["test/lockstep/test_host_directed.py", "test/lockstep/test_host_random.py"]

STAGES = {
    "latch": dict(kind="latch"),   # first, cheapest: Verilator -Wall LATCH on the mutant (a dropped default is a hardware fault)
    "coder": dict(kind="pytest", build=["make", "-C", "test/lockstep/coder"], tests=CODER_TESTS, timeout=900),
    "chip": dict(kind="pytest", build=["make", "-C", "test/lockstep", "-j2"], tests=CHIP_TESTS, timeout=1500),
    "unit_shifter": dict(kind="unit", tb="tb_shifter", dut="shifter", timeout=300),
    # differential test of the spi_target shell against the host_spi decoder (nothing else drives its pin/read ports)
    "unit_spi_target": dict(kind="unit", tb="tb_spi_target", dut="spi_target", dir="test/lockstep/spi_target",
                            rtl=["rtl/host_spi.sv", "rtl/spi_target.sv"], timeout=600),
    "unit_divider": dict(kind="unit", tb="tb_divider", dut="divider", dir="test/lockstep/divider", timeout=600),
    "unit_rot16": dict(kind="unit", tb="tb_rot16", dut="rot16", timeout=300),
    # whole chip at FIFO depth 2 and 4 (all4), every chip-level lockstep test incl. R4 (IN/OUT/FIFO/WAIT) and the hooks
    "chip_full": dict(kind="pytest", build=["make", "-C", "test/lockstep", "all4"], tests=CHIP_FULL_TESTS, timeout=3600),
    # same tests on the depth-2 build only (one Verilator build instead of two); the depth-4 tests are deselected and the
    # guard makes a stray reference to build4 inconclusive instead of a kill. Survivors go on to chip_full.
    "chip_d2": dict(kind="pytest", build=["make", "-C", "test/lockstep", "build/vproc"], tests=CHIP_FULL_TESTS,
                    args=["-k", "not depth4"], guard="build4", timeout=3600),
    "host": dict(kind="pytest", build=["bash", "-c", "make -C test/lockstep/host N=2 && make -C test/lockstep/host N=3"],
                 tests=HOST_TESTS, timeout=1800),
    "dmem": dict(kind="pytest", build=["make", "-C", "test/lockstep/dmem"], tests=["test/lockstep/test_dmem_lockstep.py", "test/lockstep/test_dmem_gaps.py", "test/lockstep/test_dmem_deep.py", "test/lockstep/test_dmem_wrap.py", "test/lockstep/test_dmem_peek.py", "test/lockstep/test_dmem_chain_n3.py", "test/lockstep/test_dmem_ring_edges.py"],
                 timeout=1800),
    "chip_d4": dict(kind="pytest", build=["make", "-C", "test/lockstep", "all4"], tests=["test/lockstep/test_chip_spi_d4.py"], timeout=1800),
    "sby_fetch": dict(kind="sby", sby="fetch.sby", task="prove", timeout=240),
    "sby_fifo": dict(kind="sby", sby="fifo.sby", task="prove", timeout=600),
    "sby_crcw": dict(kind="sby", sby="crc_width.sby", task=None, timeout=600),
    "sby_dmem2": dict(kind="sby", sby="dmem_room.sby", task="n2", timeout=900),
    "sby_dmem3": dict(kind="sby", sby="dmem_room.sby", task="n3", timeout=900),
    "sby_timing": dict(kind="sby", sby="timing.sby", task="prove", timeout=240),
    "sby_reset": dict(kind="sby", sby="reset.sby", task="prove", timeout=240),
    "sby_ni": dict(kind="sby", sby="ni.sby", task="prove", timeout=240),
}

# module name -> config. `lint` lists the files for the validity lint (the mutated file is substituted by path).
# No `cap`: every unique mutant is run (a module is "SAMPLED" in the report only if a `cap` is set).
# `prove_params`: parameter sets at which scripts/mutgen/prove.py must prove an equivalence (default: one, the defaults).
ENGINE_DEPS = ["rtl/isa_pkg.sv", "rtl/fetch.sv", "rtl/divider.sv", "rtl/crc_bank.sv", "rtl/fifo.sv", "rtl/ks_adder.sv",
               "rtl/rot16.sv", "rtl/pin_spread.sv", "rtl/sel_dup.sv", "rtl/shifter.sv"]   # as in formal/*.sby (crc_bank is the tied-off CRC shell)
SBY3 = ["sby_timing", "sby_reset", "sby_ni"]
HOST_DEPS = ["rtl/isa_pkg.sv", "rtl/sync2.sv", "rtl/host_spi.sv", "rtl/host_eng_regs.sv", "rtl/host_regs.sv",
             "rtl/host_if.sv"]
MODULES = {
    "crc_core": dict(file="rtl/crc_core.sv", top="crc_core", lint=["rtl/crc_core.sv"], stages=["latch", "coder"]),
    "crc_reg": dict(file="rtl/crc_reg.sv", top="crc_reg", lint=["rtl/crc_reg.sv"], stages=["latch", "coder"]),
    "crc_actmux": dict(file="rtl/crc_actmux.sv", top="crc_actmux", lint=["rtl/crc_actmux.sv"], stages=["latch", "coder"]),
    "line_tx": dict(file="rtl/line_tx.sv", top="line_tx", lint=["rtl/line_tx.sv"], stages=["latch", "coder"]),
    "line_rx": dict(file="rtl/line_rx.sv", top="line_rx", lint=["rtl/line_rx.sv"], stages=["latch", "coder"]),
    "shifter": dict(file="rtl/shifter.sv", top="shifter", lint=["rtl/shifter.sv"], stages=["latch", "unit_shifter", "sby_timing"]),
    "fetch": dict(file="rtl/fetch.sv", top="fetch", lint=["rtl/isa_pkg.sv", "rtl/fetch.sv"],
                  stages=["latch", "sby_fetch", "chip", "sby_timing", "sby_reset", "sby_ni"]),
    # R4 engine and its leaves (the oracle is the whole-chip lockstep vs the Python Chip, FIFO depth 2 and 4)
    "engine": dict(file="rtl/engine.sv", top="engine", lint=ENGINE_DEPS + ["rtl/engine.sv"],
                   stages=["latch"] + SBY3 + ["chip_d2", "chip_full"], prove_params=[{"FIFO_DEPTH": 2}, {"FIFO_DEPTH": 4}]),
    "fifo": dict(file="rtl/fifo.sv", top="fifo", lint=["rtl/fifo.sv"], stages=["latch", "sby_fifo", "chip_d4"] + SBY3 + ["chip_d2", "chip_full"],
                 prove_params=[{"DEPTH": 2}, {"DEPTH": 4}]),
    "divider": dict(file="rtl/divider.sv", top="divider", lint=["rtl/divider.sv"], stages=["latch", "unit_divider"] + SBY3 + ["chip_d2", "chip_full"]),
    "ks_adder": dict(file="rtl/ks_adder.sv", top="ks_adder", lint=["rtl/ks_adder.sv"], stages=["latch"] + SBY3 + ["chip_d2", "chip_full"]),
    "pin_spread": dict(file="rtl/pin_spread.sv", top="pin_spread", lint=["rtl/pin_spread.sv"],
                       stages=["latch"] + SBY3 + ["chip_d2", "chip_full"]),
    "rot16": dict(file="rtl/rot16.sv", top="rot16", lint=["rtl/rot16.sv"], stages=["latch", "unit_rot16"] + SBY3 + ["chip_d2", "chip_full"]),
    "pinmux": dict(file="rtl/pinmux.sv", top="pinmux", lint=["rtl/pinmux.sv"], stages=["latch", "chip_d2", "chip_full"],
                    prove_params=[{"N": 2}, {"N": 3}]),
    "spi_target": dict(file="rtl/spi_target.sv", top="spi_target",
                       lint=["rtl/isa_pkg.sv", "rtl/sync2.sv", "rtl/host_spi.sv", "rtl/host_eng_regs.sv",
                             "rtl/host_regs.sv", "rtl/spi_target.sv"], stages=["latch", "unit_spi_target", "chip_d2", "chip_full"]),
    "host_if": dict(file="rtl/host_if.sv", top="host_if", lint=HOST_DEPS, stages=["latch", "host"],
                    prove_params=[{"N": 2}, {"N": 3}]),
    "host_eng_regs": dict(file="rtl/host_eng_regs.sv", top="host_eng_regs", lint=["rtl/isa_pkg.sv", "rtl/host_eng_regs.sv"],
                          stages=["latch", "sby_crcw", "host", "chip_d2", "chip_full"],
                          prove_params=[{"N": 2, "E": 0}, {"N": 2, "E": 1}, {"N": 3, "E": 2}]),
    "dmem_rings": dict(file="rtl/dmem_rings.sv", top="dmem_rings", lint=["rtl/dmem_rings.sv"],
                       stages=["latch", "dmem", "sby_dmem2", "sby_dmem3"], prove_params=[{"N": 2}, {"N": 3}]),
}
# Gate-clean modules only (every survivor classified). The configured modules below are run on demand
# (workflow_dispatch input "modules") and added here once their survivors are killed or classified.
ENABLED = ["crc_core", "crc_reg", "crc_actmux", "line_tx", "line_rx", "shifter", "fetch"]

# Weekly full campaign (modules token "weekly"): the gated set plus each module once its survivors are classified.
# engine, host_if, host_eng_regs wait for branch engine-coder (CRC/coder wiring), so they are not here yet.
WEEKLY = list(ENABLED)

# crc_bank.sv is deliberately absent: it is a tied-off legacy shell (every output constant), so any mutant of it is
# trivially equivalent. The CRC logic lives in crc_core / crc_reg / crc_actmux, which the coder lockstep builds.
# chip.sv and lyrebird_chip.sv are absent on purpose for now: open PR #5 rewrites them.
SEED = 1
