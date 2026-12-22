#!/usr/bin/env python3
"""RTL mutation suite for the lockstep harness (R3 review, fix round 1).

Each mutation is a small, plausible RTL bug (exact string replacement, applied to one file). For each one this
script applies the patch, rebuilds the Verilator process, runs the lockstep suite at the Hypothesis `ci` profile and
expects it to FAIL ("killed"). The file is restored in a `finally` block from an in-memory copy (never with git, so
uncommitted work is safe), and the process is rebuilt from the clean tree at the end. A mutation that survives is a
harness gap: fix the stimulus or the checks, do not delete the mutation.

Phases per mutation:
  A. the directed tests (fast): the first failing test is recorded;
  B. the random straight-line test (500 clks, ci profile): Hypothesis shrinks the failure; the minimal program(s)
     are recorded (pasm text);
  C. only if A and B both pass: the 20k-clk long-run test.

Usage (from the repo root, after `source scripts/env.sh` and with the venv active):
  python3 scripts/mutate.py                # all mutations, writes docs/verification/mutations.md
  python3 scripts/mutate.py --only 3,5     # a subset
  python3 scripts/mutate.py --check        # only verify that every patch still applies exactly once
  python3 scripts/mutate.py --random-only  # skip the directed tests (phase A): which mutations does RANDOM stimulus kill?
                                           # writes docs/verification/mutations_random.md (R4 fuzz-bias ruling)

The script edits the RTL of the tree it lives in and rebuilds that tree's vproc: run it from a separate worktree/copy
(never in the tree where lockstep tests run). The depth-4 build is not rebuilt, its tests are deselected.
Exit status 1 when any mutation survived (or a patch no longer applies).
"""
from __future__ import annotations

import argparse
import datetime
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "docs" / "verification" / "mutations.md"
REPORT_RANDOM = ROOT / "docs" / "verification" / "mutations_random.md"
# test selection (pytest -k): the random Hypothesis tests of every R task, the 20k-clk long runs, and the rest
K_RANDOM = "random_probes or random_straightline or random_r4_lockstep or jmp_loop_lockstep"
K_LONG = "long_run"
K_DIRECTED = "not (random_probes or random_straightline or random_r4 or jmp_loop_lockstep or long_run or depth4 or random_line_chip)"   # random_line_chip: 44 min at the ci profile, lockstep-ci runs it
RANDOM_TIMEOUT = 1500
DIRECTED_TIMEOUT = 2400   # the directed suite grew (ring and firmware lockstep)


@dataclass
class Mutation:
    name: str
    why: str                              # what bug class this stands for
    file: str
    edits: list[tuple[str, str]]          # (old, new): each `old` must occur exactly once


M = Mutation
MUTATIONS = [
    M("MOV REV bit order", "per-byte instead of full 32-bit reversal in the shared shifter", "rtl/shifter.sv",
      [("assign t_r[k] = t[W-1-k];", "assign t_r[k] = t[{k[4:3], 3'd7-k[2:0]}];")]),
    M("X_DEC post-decrement", "JMP X-- tests x-1 instead of x", "rtl/engine.sv",
      [("isa_pkg::COND_X_DEC:     cond_t = x_q != '0;", "isa_pkg::COND_X_DEC:     cond_t = (x_q - 32'd1) != '0;")]),
    M("side-set on a stalled instruction", "side-set decided on the stall of this tick instead of the first tick",
      "rtl/engine.sv",
      [("(side_count_q != 5'd0) && !stalled_e;", "(side_count_q != 5'd0) && !stall_now;")]),
    M("JTAB width mask", "width 0 (= 8 bits) masks to 7 bits", "rtl/engine.sv",
      [("assign jt_mask = (t_w == 3'd0) ? 8'hFF :", "assign jt_mask = (t_w == 3'd0) ? 8'h7F :")]),
    M("JTAB base wrap", "base + index becomes base OR index (no carry into the wrap)", "rtl/engine.sv",
      [("assign jt_addr = t_base + (sh_lo[7:0] & jt_mask);", "assign jt_addr = t_base | (sh_lo[7:0] & jt_mask);")]),
    M("MATCH window", "MATCH looks at the oldest instead of the newest 16 ISR bits", "rtl/engine.sv",
      [("assign m_win = in_shr_q ? isr_q[31:16] : isr_q[15:0];", "assign m_win = in_shr_q ? isr_q[15:0] : isr_q[31:16];")]),
    M("SETR TMR priority", "the decrement wins over a SETR TMR on the same tick", "rtl/engine.sv",
      [("        if (setr_tmr)           tmr_q <= r_imm;\n        else if (tmr_q != '0)   tmr_q <= tmr_q - 16'd1;",
        "        if (tmr_q != '0)        tmr_q <= tmr_q - 16'd1;\n        else if (setr_tmr)      tmr_q <= r_imm;")]),
    M("WAIT alt path", "the alternate pc is taken on a timeout even when the condition is met", "rtl/engine.sv",
      [("assign wait_alt   = w_impl && !w_met && w_to;", "assign wait_alt   = w_impl && w_to;")]),
    M("ALU SUB carry-in", "SUB without the +1 of the two's complement", "rtl/engine.sv",
      [(".cin(alu_sub), .sum(alu_sum));", ".cin(1'b0), .sum(alu_sum));")]),
    M("illegal MOV op", "the reserved MOV op 3 is not recognised (executes instead of NOP + flag)", "rtl/engine.sv",
      [("i_mov  = op == isa_pkg::OP_MOV  && !(w[isa_pkg::F_MOV_OP_LSB+:isa_pkg::F_MOV_OP_W] == 2'd3);",
        "i_mov  = op == isa_pkg::OP_MOV;")]),
    M("X_DEC not taken", "JMP X-- does not decrement when x is zero (the model wraps to 0xFFFFFFFF)", "rtl/engine.sv",
      [("else if (is_jmp && j_cond == isa_pkg::COND_X_DEC)            x_n = x_q - 32'd1;",
        "else if (is_jmp && j_cond == isa_pkg::COND_X_DEC && x_q != '0) x_n = x_q - 32'd1;")]),
    M("side-set vs OUT/SET priority", "an OUT/SET 1 beats a side-set 0 on the chip outputs", "rtl/engine.sv",
      [("assign c_pre    = (out_q & ~smask_sh_q) | (side_on_q ? side_pins_q : 16'h0000);",
        "assign c_pre    = out_q | (side_on_q ? side_pins_q : 16'h0000);")]),
    M("PIN_SIDE shadow removed", "chip outputs use the live side-set mask (no one-clk model-order shadow)",
      "rtl/engine.sv",
      [("assign c_pre    = (out_q & ~smask_sh_q) |", "assign c_pre    = (out_q & ~smask) |"),
       ("assign c_oe_pre = oe_q | (side_on_q ? smask_sh_q : 16'h0000);",
        "assign c_oe_pre = oe_q | (side_on_q ? smask : 16'h0000);")]),
    M("DIV shadow compare", "a host DIV write is compared with the live period instead of the last written config",
      "rtl/engine.sv",
      [("(cw_div_frac != div_cfg_frac_q || cw_div_int != div_cfg_int_q);",
        "(cw_div_frac != div_frac_q || cw_div_int != div_int_q);")]),
    M("MOV PINS gather base", "MOV src PINS rotates by jmp_pin instead of in_base", "rtl/engine.sv",
      [("(m_src == isa_pkg::MOVREG_PINS) ? {2'b00, in_base_q} : 6'd0;",
        "(m_src == isa_pkg::MOVREG_PINS) ? {2'b00, jmp_pin_q} : 6'd0;")]),
    # ---- R4
    M("autopush threshold off-by-one", "IN autopush fires at isr_cnt + n > threshold instead of >=", "rtl/engine.sv",
      [("assign ap_fire   = autopush_q && (need_le0 || n6 >= need_push[5:0]);",
        "assign ap_fire   = autopush_q && (need_le0 || n6 > need_push[5:0]);")]),
    M("PULL-empty copies X", "a non-blocking PULL on an empty FIFO copies Y instead of X into the OSR", "rtl/engine.sv",
      [("osr_q     <= txf_empty ? x_q : txf_dout;", "osr_q     <= txf_empty ? y_q : txf_dout;")]),
    M("FIFO full flag", "the FIFO reports full one word early", "rtl/fifo.sv",
      [("assign full    = count_q == CW'(DEPTH);", "assign full    = count_q == CW'(DEPTH - 1);")]),
    M("WAIT IRQ timeout alt", "a WAIT IRQ never takes its timeout alternate pc (stalls on instead)", "rtl/engine.sv",
      [("assign wait_alt   = w_impl && !w_met && w_to;", "assign wait_alt   = w_impl && !w_met && w_to && !w_irq;"),
       ("assign wait_stall = !w_met && (ps_wait_nto || (ps_wait_to && tmr_q != '0));",
        "assign wait_stall = !w_met && (ps_wait_nto || w_irq || (ps_wait_to && tmr_q != '0));")]),
    M("IRQ clear race", "a set and a clear of the same flag in one clk: the set wins instead of the clear", "rtl/chip.sv",
      [("else       irq_flags <= (irq_flags | irq_set_all) & ~(irq_clr_all | irq_flags_clr);",
        "else       irq_flags <= (irq_flags & ~(irq_clr_all | irq_flags_clr)) | irq_set_all;")]),
    M("OSRE cond", "OSRE is true only above the pull threshold (> instead of >=)", "rtl/engine.sv",
      [("assign osre      = osr_cnt_q >= pull_thr_q;", "assign osre      = osr_cnt_q > pull_thr_q;")]),
    M("OUT PC value", "OUT PC jumps to the unshifted, unmasked OSR instead of the value shifted out", "rtl/engine.sv",
      [("else if (is_out)                               pc_load_val = out_val[AW-1:0];",
        "else if (is_out)                               pc_load_val = osr_s[AW-1:0];")]),
]


def sh(cmd: list[str], env_extra: dict | None = None, timeout: int | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.update(env_extra or {})
    try:
        return subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or b"").decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
        return subprocess.CompletedProcess(cmd, 124, out + "\n[timeout]", "")


def build() -> None:
    r = sh(["make", "-C", "test/lockstep", "-j2"])
    if r.returncode:
        raise RuntimeError("vproc build failed (mutation does not compile?):\n" + r.stdout[-2000:] + r.stderr[-2000:])


def pytest(args: list[str], timeout: int) -> subprocess.CompletedProcess:
    return sh([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "test/lockstep", *args],
              {"HYPOTHESIS_PROFILE": "ci"}, timeout)


def failed(r: subprocess.CompletedProcess) -> bool:
    """A test failed or errored. The exit status alone is not enough: a partial run (-k) can trip the session's
    coverage check (exit 1) without any test failing."""
    return r.returncode == 124 or bool(re.search(r"\b\d+ (failed|error)", r.stdout)) or "Interrupted" in r.stdout


def failed_test(out: str) -> str | None:
    m = re.search(r"^FAILED \S+::(\w+)", out, re.M)
    return m.group(1) if m else None


def programs(out: str) -> str:
    """The shrunk pasm programs of a failing random test, one line per engine."""
    parts = []
    for m in re.finditer(r"--- engine (\d) program \(pasm\) ---\n(.*?)(?=\n(?:E\s*)?\n|\Z)", re.sub(r"^E {3,}", "", out, flags=re.M), re.S):
        body = "; ".join(x.strip() for x in m.group(2).splitlines() if x.strip())
        parts.append(f"e{m.group(1)}: {body}")
    mm = re.search(r"mismatch after model cycle (\d+) \(phase (\w+)\); keys: ([^\n]+)", out)
    if mm:
        parts.append(f"first diff at clk {mm.group(1)}: {mm.group(3)}")
    return " | ".join(parts) or "(no program in output)"


def run_one(i: int, mut: Mutation, random_only: bool = False) -> dict:
    path = ROOT / mut.file
    original = path.read_text()
    text = original
    for old, new in mut.edits:
        if text.count(old) != 1:
            raise RuntimeError(f"mutation {i} '{mut.name}': patch text occurs {text.count(old)} times in {mut.file}: {old!r}")
        text = text.replace(old, new)
    res = {"i": i, "name": mut.name, "why": mut.why, "killed": False, "by": "", "program": ""}
    try:
        path.write_text(text)
        build()
        if not random_only:
            a = pytest(["-k", K_DIRECTED], DIRECTED_TIMEOUT)
            if failed(a):
                res.update(killed=True, by=f"directed: {failed_test(a.stdout) or 'collection/other'}")
        b = pytest(["-k", K_RANDOM], RANDOM_TIMEOUT)
        if failed(b):
            res.update(killed=True, program=programs(b.stdout))
            res["by"] = (res["by"] + "; " if res["by"] else "") + "random 500-clk"
        elif not res["killed"]:
            c = pytest(["-k", K_LONG], RANDOM_TIMEOUT)
            if failed(c):
                res.update(killed=True, by="long 20k-clk", program=programs(c.stdout))
    finally:
        path.write_text(original)
    return res


def write_report(results: list[dict], random_only: bool = False) -> None:
    killed = sum(r["killed"] for r in results)
    L = ["# RTL mutation results", "",
         f"Generated by `scripts/mutate.py` on {datetime.date.today().isoformat()}: {killed} of {len(results)} "
         "mutations killed by the lockstep suite (Hypothesis `ci` profile, derandomized).", "",
         "Each mutation is applied to the RTL, the Verilator process is rebuilt, and the lockstep suite must fail. "
         "The program column is the Hypothesis-shrunk failing input of the random test (pasm). A survivor is a "
         "harness gap and must be fixed in the stimulus or the checks.", "",
         "| # | Mutation | Bug class | Result | Caught by | Shrunk program |", "|---|---|---|---|---|---|"]
    for r in results:
        L.append(f"| {r['i']} | {r['name']} | {r['why']} | {'killed' if r['killed'] else '**SURVIVED**'} | "
                 f"{r['by'] or '-'} | {r['program'].replace('|', '/') or '-'} |")
    only_directed = [r for r in results if r["killed"] and "random" not in r["by"] and "long" not in r["by"]]
    if only_directed:
        L += ["", "Killed by a directed test only (the 500-clk random test passed with the mutation in place, a "
              "sensitivity gap of the random stimulus, tracked): " + ", ".join(f"#{r['i']} {r['name']}" for r in only_directed) + "."]
    only_random = [r for r in results if r["killed"] and r["by"] == "random 500-clk"]
    if only_random:
        L += ["", "Killed by the random test only (no directed test catches it; a directed test should be added): "
              + ", ".join(f"#{r['i']} {r['name']}" for r in only_random) + "."]
    if random_only:
        L[2] = L[2].replace("by the lockstep suite", "by the RANDOM tests alone (directed tests excluded)")
    out = REPORT_RANDOM if random_only else REPORT
    out.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(L) + "\n"
    # hand-maintained sections (every "## " heading and what follows, e.g. "Generated mutation campaign") survive a rerun
    if out.exists():
        old = out.read_text()
        i = old.find("\n## ")
        if i >= 0:
            text += old[i:] if old[i:].endswith("\n") else old[i:] + "\n"
    out.write_text(text)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="comma-separated 1-based mutation numbers")
    ap.add_argument("--part", metavar="I/N", help="run every N-th mutation starting at I (1-based): the CI split")
    ap.add_argument("--check", action="store_true", help="only verify the patches apply exactly once")
    ap.add_argument("--random-only", action="store_true", help="skip the directed tests: random stimulus alone must kill")
    args = ap.parse_args()
    chosen = [int(x) for x in args.only.split(",")] if args.only else list(range(1, len(MUTATIONS) + 1))
    if args.part:
        part, parts = (int(x) for x in args.part.split("/"))
        if not 1 <= part <= parts:
            ap.error(f"--part {args.part}: I must be in 1..N")
        chosen = chosen[part - 1::parts]
    bad = 0
    for i, m in enumerate(MUTATIONS, 1):
        text = (ROOT / m.file).read_text()
        for old, _ in m.edits:
            if text.count(old) != 1:
                print(f"mutation {i} '{m.name}': patch text occurs {text.count(old)} times", file=sys.stderr)
                bad = 1
    if args.check or bad:
        print("all patches apply" if not bad else "patches out of date")
        return bad
    build()
    base = pytest(["-k", K_DIRECTED], DIRECTED_TIMEOUT)
    if failed(base):
        print("the unmutated directed suite fails; fix that first:\n" + base.stdout[-3000:], file=sys.stderr)
        return 2
    results = []
    try:
        for i in chosen:
            r = run_one(i, MUTATIONS[i - 1], args.random_only)
            print(f"[{i}/{len(MUTATIONS)}] {r['name']}: {'killed' if r['killed'] else 'SURVIVED'} ({r['by']})", flush=True)
            results.append(r)
    finally:
        build()  # leave a vproc built from the clean tree
    if not args.only and not args.part:
        write_report(results, args.random_only)
    survivors = [r for r in results if not r["killed"]]
    for r in survivors:
        print(f"SURVIVOR: {r['name']} -- {r['why']}", file=sys.stderr)
    return 1 if survivors else 0


if __name__ == "__main__":
    sys.exit(main())
