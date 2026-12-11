#!/usr/bin/env python3
"""Planted-bug kills for the formal proofs (F1a). Each mutant patches a COPY of rtl/ (never the tree), runs the
sby file of the property it should break, and expects FAIL. Usage: formal/mutate.py [--only name,name]
Exit 1 if a mutant survives or a patch does not apply exactly once."""
import re, shutil, subprocess, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
E, F = "rtl/engine.sv", "rtl/fetch.sv"
MUTANTS = [
    # name, sby file, file, old, new
    ("T-stall-consumes-delay", "timing", E, "else if (!stall_now)     delay_left_q <= i_delay;",
     "else delay_left_q <= i_delay;"),
    ("T-delay-off-by-one", "timing", E, "else if (!stall_now)     delay_left_q <= i_delay;",
     "else if (!stall_now)     delay_left_q <= i_delay + DW'(1);"),
    ("T-delay-decrement-2", "timing", E, "delay_left_q <= delay_left_q - DW'(1);",
     "delay_left_q <= (delay_left_q > DW'(1)) ? delay_left_q - DW'(2) : '0;"),
    ("T-stall-moves-pc", "timing", E, "assign adv     = execute && !stall_now;", "assign adv     = execute;"),
    ("R-x-not-reset", "reset", E, "      x_q           <= '0;\n", ""),
    ("R-smask-sh-not-reset", "reset", E, "if (clear) smask_sh_q <= '0;\n    else       smask_sh_q <= smask;",
     "if (1'b0) smask_sh_q <= '0;\n    else       smask_sh_q <= smask;"),
    ("R-pc-not-reset", "reset", F, "if (clear) pc_q <= '0;", "if (1'b0) pc_q <= '0;"),
    ("N-irq-leaks-into-jmp", "ni", E, "isa_pkg::COND_NOT_X:     cond_t = x_q == '0;",
     "isa_pkg::COND_NOT_X:     cond_t = (x_q == '0) ^ irq_in[0];"),
    ("N-dmem-data-leaks-into-pins", "ni", E, "assign wr_val  = is_set ? s_imm : mov_val[15:0];",
     "assign wr_val  = (is_set ? s_imm : mov_val[15:0]) ^ dm_rdata[15:0];"),
    ("N-irq-leaks-into-delay", "ni", E, "else if (!stall_now)     delay_left_q <= i_delay;",
     "else if (!stall_now)     delay_left_q <= irq_in[0] ? DW'(0) : i_delay;"),
]

def main():
    only = None
    if "--only" in sys.argv:
        only = set(sys.argv[sys.argv.index("--only") + 1].split(","))
    bad = 0
    for name, task, f, old, new in MUTANTS:
        if only and name not in only:
            continue
        with tempfile.TemporaryDirectory(prefix="fm_") as t:
            t = Path(t)
            shutil.copytree(ROOT / "rtl", t / "rtl", ignore=shutil.ignore_patterns("sim", "stubs"))
            shutil.copytree(ROOT / "formal", t / "formal", ignore=shutil.ignore_patterns("work"))
            p = t / f
            s = p.read_text()
            if s.count(old) != 1:
                print(f"{name}: PATCH DOES NOT APPLY ({s.count(old)} matches)"); bad += 1; continue
            p.write_text(s.replace(old, new))
            t0 = time.time()
            r = subprocess.run(["sby", "-f", "-d", "work/m", f"{task}.sby", "prove"], cwd=t / "formal",
                               capture_output=True, text=True)
            out = r.stdout + r.stderr
            fail = r.returncode != 0 and re.search(r"Assert failed|DONE \(FAIL", out)
            asserts = sorted(set(re.findall(r"Assert failed in \S+: (\S+)", out)))[:2]
            print(f"{name}: {'KILLED' if fail else 'SURVIVED (rc=%d)' % r.returncode} [{task}] {time.time()-t0:.0f}s {asserts}")
            if not fail:
                bad += 1
    sys.exit(1 if bad else 0)

main()
