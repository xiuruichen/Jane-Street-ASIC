#!/usr/bin/env python3
"""Planted-bug check for the chip-level SPI lockstep (test/lockstep/test_chip_spi.py).

Each mutant edits one line of chip.sv / host_if.sv / polyglot_chip.sv, rebuilds the lockstep process, runs the chip
test and must FAIL (CAUGHT). A mutant that passes (SURVIVED) is a coverage gap and the script exits 1. The files are
restored (git checkout) and the process rebuilt at the end. Run from anywhere inside WSL with the env sourced:
  python3 test/lockstep/host/plant_bugs.py [mutant-id ...]      (CHIP_EXAMPLES=15 by default; ~1.5 min per mutant)
"""
import os
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
LS = os.path.join(ROOT, "test", "lockstep")

# id, file, old (must occur exactly once), new, what it breaks
MUTANTS = [
    ("w1c_order", "rtl/chip.sv",
     "irq_flags <= ((irq_flags | irq_set_all) & ~irq_clr_all) & ~irq_flags_clr;",
     "irq_flags <= ((irq_flags & ~irq_flags_clr) | irq_set_all) & ~irq_clr_all;",
     "host W1C applied before the engine sets (set wins over the host clear)"),
    ("imem_running", "rtl/host_if.sv",
     "imem_we[e] = ~eng_running[e];", "imem_we[e] = 1'b1;",
     "IMEM write accepted while the engine runs"),
    ("imem_no_wrerr", "rtl/host_if.sv",
     "imem_bad | exec_bad |", "exec_bad |",
     "refused IMEM write does not raise wr_err"),
    ("host_ovf_never", "rtl/chip.sv",
     "host_ovf_set[e] = s_tx_push[e] && e_tx_full[e];", "host_ovf_set[e] = 1'b0;",
     "TX push into a full FIFO does not set host_ovf"),
    ("tx_all_engines", "rtl/chip.sv",
     "s_tx_push[e]    = hq_valid && hq_kind == 2'd3 && hq_eng == 2'(e);",
     "s_tx_push[e]    = hq_valid && hq_kind == 2'd3;",
     "TX push goes to every engine"),
    ("irq_out_unmasked", "rtl/host_if.sv",
     "assign irq_out = |(irq_flags & irq_out_mask);", "assign irq_out = |irq_flags;",
     "IRQ_OUT ignores the mask"),
    ("status_swap", "rtl/host_if.sv",
     "irq_flags, eov4, unf4, ovf4, run4};", "irq_flags, eov4, ovf4, unf4, run4};",
     "STATUS host_ovf / host_unf fields swapped"),
    ("waddr_off", "rtl/host_if.sv",
     "assign imem_waddr = op_addr[7:0];", "assign imem_waddr = op_addr[7:0] + 8'(op_eng);",
     "IMEM write address skewed by the engine index"),
    ("imem_mux", "rtl/polyglot_chip.sv",
     "assign imem_a[e*8+:8] = imem_we[e] ? imem_waddr : imem_addr[e*isa_pkg::ISA_IMEM_AW+:isa_pkg::ISA_IMEM_AW];",
     "assign imem_a[e*8+:8] = imem_addr[e*isa_pkg::ISA_IMEM_AW+:isa_pkg::ISA_IMEM_AW];",
     "host write address never reaches the macro"),
    ("ctrl_halt_bit", "rtl/host_if.sv",
     "assign host_halt    = c_we ? c_val[16 +: N] : '0;", "assign host_halt    = c_we ? c_val[17 +: N] : '0;",
     "CTRL halt mask shifted"),
    ("wrerr_sticky", "rtl/host_if.sv",
     "(wr_err_q & ~err_clr[isa_pkg::REG_ST_WR_ERR_LSB]);", "wr_err_q;",
     "wr_err cannot be cleared by ERR_FLAGS W1C"),
    ("pin_sync", "rtl/chip.sv",
     ".pins_in(pin_in_s | pin_fb)", ".pins_in(pin_in_raw | pin_fb)",
     "engine input pins bypass the 2-flop synchronizer"),
]


def sh(cmd, **kw):
    return subprocess.run(cmd, shell=True, cwd=ROOT, capture_output=True, text=True, **kw)


def main():
    want = sys.argv[1:]
    env = dict(os.environ, HYPOTHESIS_PROFILE="ci", CHIP_EXAMPLES=os.environ.get("CHIP_EXAMPLES", "15"))
    results = []
    try:
        for mid, f, old, new, what in MUTANTS:
            if want and mid not in want:
                continue
            p = os.path.join(ROOT, f)
            src = open(p).read()
            if src.count(old) != 1:
                results.append((mid, "BAD-PATTERN", what))
                continue
            open(p, "w").write(src.replace(old, new))
            try:
                b = sh("make -C test/lockstep -j2 build/vproc 2>&1")
                t = subprocess.run("python -m pytest -q -x test_chip_spi.py", shell=True, cwd=LS, env=env,
                                   capture_output=True, text=True)
                results.append((mid, "SURVIVED" if t.returncode == 0 else "CAUGHT", what))
            finally:
                open(p, "w").write(src)
            print(results[-1], flush=True)
    finally:
        sh("make -C test/lockstep -j2 2>&1")
    print("\n".join(f"{m:18s} {r:10s} {w}" for m, r, w in results))
    return int(any(r != "CAUGHT" for _, r, _ in results))


if __name__ == "__main__":
    sys.exit(main())
