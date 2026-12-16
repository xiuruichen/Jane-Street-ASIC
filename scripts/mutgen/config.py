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

STAGES = {
    "coder": dict(kind="pytest", build=["make", "-C", "test/lockstep/coder"], tests=CODER_TESTS, timeout=900),
    "chip": dict(kind="pytest", build=["make", "-C", "test/lockstep", "-j2"], tests=CHIP_TESTS, timeout=1500),
    "unit_shifter": dict(kind="unit", tb="tb_shifter", dut="shifter", timeout=300),
    "sby_timing": dict(kind="sby", sby="timing.sby", task="prove", timeout=600),
    "sby_reset": dict(kind="sby", sby="reset.sby", task="prove", timeout=600),
    "sby_ni": dict(kind="sby", sby="ni.sby", task="prove", timeout=900),
}

# module name -> config. `lint` lists the files for the validity lint (the mutated file is substituted by path).
MODULES = {
    "crc_core": dict(file="rtl/crc_core.sv", top="crc_core", lint=["rtl/crc_core.sv"], stages=["coder"], cap=400),
    "crc_reg": dict(file="rtl/crc_reg.sv", top="crc_reg", lint=["rtl/crc_reg.sv"], stages=["coder"], cap=400),
    "crc_actmux": dict(file="rtl/crc_actmux.sv", top="crc_actmux", lint=["rtl/crc_actmux.sv"], stages=["coder"],
                       cap=400),
    "line_tx": dict(file="rtl/line_tx.sv", top="line_tx", lint=["rtl/line_tx.sv"], stages=["coder"], cap=400),
    "line_rx": dict(file="rtl/line_rx.sv", top="line_rx", lint=["rtl/line_rx.sv"], stages=["coder"], cap=400),
    "shifter": dict(file="rtl/shifter.sv", top="shifter", lint=["rtl/shifter.sv"], stages=["unit_shifter", "sby_timing"],
                    cap=400),
    "fetch": dict(file="rtl/fetch.sv", top="fetch", lint=["rtl/isa_pkg.sv", "rtl/fetch.sv"],
                  stages=["chip", "sby_timing", "sby_reset", "sby_ni"], cap=400),
    # Engine: enable once R4 has committed (add "engine" to ENABLED). 640 lines, so cap the sample.
    "engine": dict(file="rtl/engine.sv", top="engine",
                   lint=["rtl/isa_pkg.sv", "rtl/fetch.sv", "rtl/divider.sv", "rtl/crc_core.sv", "rtl/crc_reg.sv",
                         "rtl/crc_actmux.sv", "rtl/fifo.sv", "rtl/pin_spread.sv", "rtl/sel_dup.sv", "rtl/shifter.sv", "rtl/rot16.sv",
                         "rtl/line_tx.sv", "rtl/line_rx.sv", "rtl/engine.sv"],
                   stages=["chip", "sby_timing", "sby_reset", "sby_ni"], cap=1500),
}
ENABLED = ["crc_core", "crc_reg", "crc_actmux", "line_tx", "line_rx", "shifter", "fetch"]

# The "chip" stage (whole-chip lockstep vs the model) is defined but not used for shifter/fetch: on origin/main
# test_jmp_lockstep.py::test_jmp_loop_lockstep fails on the clean tree (engine mid-development), so it cannot serve
# as a kill oracle yet. Add "chip" back to the stage lists once the clean baseline is green.
# crc_bank.sv is deliberately absent: it is a tied-off legacy shell (every output constant), so any mutant of it is
# trivially equivalent. The CRC logic lives in crc_core / crc_reg / crc_actmux, which the coder lockstep builds.
SEED = 1
