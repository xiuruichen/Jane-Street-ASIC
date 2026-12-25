#!/usr/bin/env python3
"""Planted-bug kills for the formal proofs (F1a). Each mutant patches a COPY of rtl/ (never the tree), runs the
sby file of the property it should break, and expects FAIL. Usage: formal/mutate.py [--join] [--only name,name]
MUTATE_LOGS=dir keeps the solver logs.
Exit 1 if a mutant survives or a patch does not apply exactly once."""
import os, re, shutil, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
E, F, FI, FT = "rtl/engine.sv", "rtl/fetch.sv", "rtl/fifo.sv", "rtl/fifo_tx2.sv"
MUTANTS = [
    # name, sby file, file, old, new
    ("T-stall-consumes-delay", "timing", E, "else if (!stall_now)     delay_left_q <=",
     "else delay_left_q <="),
    ("T-delay-off-by-one", "timing", E, "delay_left_q <= exec_q ? '0 : i_delay;",
     "delay_left_q <= exec_q ? '0 : i_delay + DW'(1);"),
    ("T-injected-delay", "timing", E, "delay_left_q <= exec_q ? '0 : i_delay;", "delay_left_q <= i_delay;"),
    ("C-ack-loses-to-overflow", "fifo", E, "if (flags_w1c && cfg_wdata[4])", "if (flags_w1c && cfg_wdata[4] && !ovf_set)"),
    ("T-delay-decrement-2", "timing", E, "delay_left_q <= delay_left_q - DW'(1);",
     "delay_left_q <= (delay_left_q > DW'(1)) ? delay_left_q - DW'(2) : '0;"),
    ("T-stall-moves-pc", "timing", E, "assign adv     = execute && !stall_now;", "assign adv     = execute;"),
    ("R-x-not-reset", "reset", E, "      x_q           <= '0;\n", ""),
    ("R-smask-sh-not-reset", "reset", E, "if (clear) smask_sh_q <= '0;\n    else       smask_sh_q <= smask;",
     "if (1'b0) smask_sh_q <= '0;\n    else       smask_sh_q <= smask;"),
    ("I-write-refetch-1-clk", "fetch", F, "else if (imem_wr)  blk_q <= 2'd2;", "else if (imem_wr)  blk_q <= 2'd1;"),
    ("I-write-no-refetch", "fetch", F, "else if (imem_wr)  blk_q <= 2'd2;", ""),
    ("I-restart-no-refetch", "fetch", F, "else if (restart)  blk_q <= 2'd1;", ""),
    ("I-no-tick-guard", "fetch", F, "assign ok = (blk_q == 2'd0) && !go_q;", "assign ok = (blk_q == 2'd0);"),
    ("I-exec-word-lost", "fetch", F, "exec_hold ? (exec_load ? exec_word : ir_q) : imem_q", "exec_load ? exec_word : imem_q"),
    ("R-pc-not-reset", "reset", F, "if (clear) pc_q <= '0;", "if (1'b0) pc_q <= '0;"),
    ("N-irq-leaks-into-jmp", "ni", E, "isa_pkg::COND_NOT_X:     cond_t = x_q == '0;",
     "isa_pkg::COND_NOT_X:     cond_t = (x_q == '0) ^ irq_in[0];"),
    ("N-dmem-data-leaks-into-pins", "ni", E, "assign wr_val  = is_set ? s_imm : is_out ? out_val[15:0] : mov_val[15:0];",
     "assign wr_val  = (is_set ? s_imm : is_out ? out_val[15:0] : mov_val[15:0]) ^ dm_rdata[15:0];"),
    ("N-irq-leaks-into-delay", "ni", E, "delay_left_q <= exec_q ? '0 : i_delay;",
     "delay_left_q <= (exec_q || irq_in[0]) ? '0 : i_delay;"),
    # F1 (c) FIFO invariants and the engine's FIFO rules
    # (RX FIFO `fifo.sv` push-into-full is not reachable: the engine gates it, C4; the TX FIFO is fifo_tx2 now)
    ("C-fifo-overflow", "fifo", FT, "assign b_ok    = push_b && room_b;", "assign b_ok    = push_b;"),
    ("C-fifo-underflow", "fifo", FI, "assign pop_ok  = pop && (!empty || push);", "assign pop_ok  = pop;"),
    ("C-fifo-wrong-head", "fifo", FI, "assign dout    = mem[rd_q];", "assign dout    = mem[wr_q];"),
    ("C-fifo-count-no-decrement", "fifo", FI, "else if (pop_ok && !push_ok) count_q <= count_q - CW'(1);",
     "else if (pop_ok && !push_ok) count_q <= count_q;"),
    # two-writer TX FIFO (docs/isa.md "Per-clk service order": chain/ring landing first, then the host push, both land)
    ("C-tx2-overflow-a", "fifo", FT, "assign a_ok    = push_a && room_a;", "assign a_ok    = push_a;"),
    ("C-tx2-b-ignores-a", "fifo", FT, "assign room_b  = a_ok ? room_a2 : room_a;", "assign room_b  = room_a;"),
    ("C-tx2-b-overwrites-a", "fifo", FT, "mem[a_ok ? wr_q + PW'(1) : wr_q] <= din_b;", "mem[wr_q] <= din_b;"),
    ("C-tx2-one-wr-step", "fifo", FT, "wr_q    <= wr_q + PW'(a_ok) + PW'(b_ok);", "wr_q    <= wr_q + PW'(a_ok | b_ok);"),
    ("C-tx2-a-drops-when-b", "fifo", FT, "assign a_ok    = push_a && room_a;", "assign a_ok    = push_a && room_a && !push_b;"),
    ("C-pull-empty-copies-y", "fifo", E, "osr_q     <= txf_empty ? x_q : txf_dout;", "osr_q     <= txf_empty ? y_q : txf_dout;"),
    ("C-pull-empty-keeps-count", "fifo", E, "osr_q     <= txf_empty ? x_q : txf_dout;\n        osr_cnt_q <= 6'd0;",
     "osr_q     <= txf_empty ? x_q : txf_dout;\n        osr_cnt_q <= txf_empty ? osr_cnt_q : 6'd0;"),
    ("C-ovf-not-sticky", "fifo", E, "if (ovf_set) ovf_q <= 1'b1;", "ovf_q <= ovf_set;"),
    ("C-push-into-full-rx", "fifo", E, "(pp_run && !pp_pull && !rxf_full);", "(pp_run && !pp_pull);"),
    # R4 state groups: FIFO (count/ptr), IN/OUT (counters, OSR/RX data), WAIT (stalled), IRQ (flag pulses, irq_in leaks)
    ("R-fifo-count-not-reset", "reset", FI, "      wr_q    <= '0;\n      count_q <= '0;\n", "      wr_q    <= '0;\n"),
    ("R-osr-cnt-not-reset", "reset", E, "      osr_cnt_q     <= OSR_EMPTY_CNT[5:0];\n", ""),
    ("R-ovf-not-reset", "reset", E, "      ovf_q         <= 1'b0;\n      irq_set_q", "      irq_set_q"),
    ("R-stalled-not-reset", "reset", E, "      stalled_q     <= 1'b0;\n      illegal_q     <= 1'b0;\n      ovf_q",
     "      illegal_q     <= 1'b0;\n      ovf_q"),
    ("R-irq-set-not-reset", "reset", E, "      irq_set_q     <= '0;\n      irq_clr_q", "      irq_clr_q"),
    ("N-irq-leaks-into-wait-pin", "ni", E, "(w_src == isa_pkg::WAITSRC_PIN) ? pins_in[4'(in_base_q + w_idx[3:0])] :",
     "(w_src == isa_pkg::WAITSRC_PIN) ? (pins_in[4'(in_base_q + w_idx[3:0])] ^ irq_in[0]) :"),
    ("N-irq-leaks-into-rx-fifo", "ni", E, ".din(is_in ? isr_new : isr_q)", ".din(is_in ? isr_new : (isr_q ^ {24'h0, irq_in}))"),
    ("N-irq-leaks-into-osr", "ni", E, "assign osr_new  = out_shr_q ? sh_y : (sh_y & ~therm);",
     "assign osr_new  = (out_shr_q ? sh_y : (sh_y & ~therm)) ^ {24'h0, irq_in};"),
    ("N-dmem-leaks-into-tx-pull", "ni", E, "osr_q     <= txf_empty ? x_q : txf_dout;", "osr_q     <= txf_empty ? x_q : (txf_dout ^ dm_rdata);"),
    # chip level (f_chip_ni.sv): leaks through the shared logic
    ("C-tdm-skips-idle-slot", "chip_ni:k0", "rtl/dmem_rings.sv", "slot_r <= (slot_r == SW'(N)) ?",
     "slot_r <= (slot_r == SW'(N) || (slot_r == SW'(N - 1) && !en_a)) ?"),
    ("C-host-slot-waits-for-engine", "chip_ni:k0", "rtl/dmem_rings.sv", "      if (host_kind != 3'd0 && !(",
     "      if (host_kind != 3'd0 && !rx_ne[N-1] && !("),
    ("C-ring-room-shared", "chip_ni:k1", "rtl/dmem_rings.sv", "tx_room2[e] : tx_room1[e];", "tx_room2[e] : (tx_room1[e] & tx_room1[0]);"),
    ("C-pin-merge-ignores-oe", "chip_ni:k1", "rtl/pinmux.sv", "val = val | (eng_out[e*16+:16] & drv);", "val = val | (eng_out[e*16+:16] & ~P_IN_ONLY);"),
    ("C-write-refused-by-other-engine", "chip_ni:k0", "rtl/host_regs.sv", ".running(eng_running[e])", ".running(|eng_running)"),
    ("C-program-load-writes-both", "chip_ni:k0", "rtl/host_if.sv", "if (imem_op && op_eng == 2'(e)) begin", "if (imem_op) begin"),
    ("C-imem-write-refused-by-other-engine", "chip_ni:k1", "rtl/host_if.sv", "imem_we[e] = ~eng_running[e];", "imem_we[e] = ~|eng_running;"),
]

# The same bugs planted against the proof of the whole chip with both real engines (chip_join.sby): the seven leaks in the shared
# logic and two in the engine that the chip-level miter with abstract engines cannot see. Run with --join; not counted twice.
# (The dm_rdata leaks of the engine do not belong here: rtl/chip.sv ties that input to 0, so on their own they change nothing in the
# real chip. JOIN_ONLY has two leaks that carry the other engine's DMEM words for real.)
# MUTATE_REPLAY=1 also replays the host session of join_sim from reset on each leaky chip: an assertion that fails there is a
# violation that really happens, not only a step the induction cannot take. The replay is reported, it does not decide.
JOIN = {"C-tdm-skips-idle-slot": "k0", "C-host-slot-waits-for-engine": "k0", "C-ring-room-shared": "k1", "C-pin-merge-ignores-oe": "k1",
        "C-write-refused-by-other-engine": "k0", "C-program-load-writes-both": "k0", "C-imem-write-refused-by-other-engine": "k1",
        "N-irq-leaks-into-jmp": "k0", "N-irq-leaks-into-osr": "k1"}
JOIN_ONLY = [
    ("J-read-bus-leaks-into-pins", "chip_join:k1", "rtl/chip.sv", ".dm_rdata(32'd0)", ".dm_rdata(dmem_q)",
     E, "assign wr_val  = is_set ? s_imm : is_out ? out_val[15:0] : mov_val[15:0];",
     "assign wr_val  = (is_set ? s_imm : is_out ? out_val[15:0] : mov_val[15:0]) ^ dm_rdata[15:0];"),
    ("J-ring-word-lands-in-both", "chip_join:k0", "rtl/dmem_rings.sv", "tx_land_a[k] = rdp_v_q && (rdp_e_q == 2'(k));", "tx_land_a[k] = rdp_v_q;"),
]


def run(mutant):
    """Returns (caught, one line of report)."""
    name, task, *edits = mutant          # edits: file, old, new, and again for a leak that needs two places
    stem, _, sub = task.partition(":")
    with tempfile.TemporaryDirectory(prefix="fm_") as t:
        t = Path(t)
        shutil.copytree(ROOT / "rtl", t / "rtl", ignore=shutil.ignore_patterns("stubs"))
        shutil.copytree(ROOT / "formal", t / "formal", ignore=shutil.ignore_patterns("work"))
        for f, old, new in zip(edits[0::3], edits[1::3], edits[2::3]):
            p = t / f
            s = p.read_text()
            if s.count(old) != 1:
                return False, f"{name}: PATCH DOES NOT APPLY ({s.count(old)} matches)"
            p.write_text(s.replace(old, new))
        t0 = time.time()
        r = subprocess.run(["sby", "-f", "-d", "work/m", f"{stem}.sby", sub or "prove"], cwd=t / "formal",
                           capture_output=True, text=True)
        out = r.stdout + r.stderr
        if logs := os.environ.get("MUTATE_LOGS"):
            Path(logs).mkdir(parents=True, exist_ok=True)
            (Path(logs) / f"{name}.{stem}.log").write_text(out)
        fail = r.returncode != 0 and re.search(r"Assert failed|DONE \(FAIL", out)
        asserts = sorted(set(re.findall(r"Assert failed in \S+: (\S+)", out)))[:2]
        real = ""
        if os.environ.get("MUTATE_REPLAY"):
            (t / "sw").symlink_to(ROOT / "sw")
            shutil.rmtree(t / "formal/join_sim/work", ignore_errors=True)
            q = subprocess.run(["bash", "formal/join_sim/run.sh"], cwd=t, capture_output=True, text=True)
            hit = re.search(r"f_join\.sv:(\d+): Assertion failed", q.stdout + q.stderr)
            src = (t / "formal/f_join.sv").read_text().splitlines()[int(hit[1]) - 1].strip()[:110] if hit else ""
            real = f" replay from reset: rc={q.returncode} " + (f"line {hit[1]}: {src}" if hit else "no violation in this session")
            if logs:
                (Path(logs) / f"{name}.replay.log").write_text(q.stdout + q.stderr)
        return bool(fail), (f"{name}: {'KILLED' if fail else 'SURVIVED (rc=%d)' % r.returncode} "
                            f"[{task}] {time.time()-t0:.0f}s {asserts}{real}")


def main():
    only = None
    if "--only" in sys.argv:
        only = set(sys.argv[sys.argv.index("--only") + 1].split(","))
    todo = MUTANTS
    if "--join" in sys.argv:
        todo = [(m[0], f"chip_join:{JOIN[m[0]]}", *m[2:]) for m in MUTANTS if m[0] in JOIN] + JOIN_ONLY
    todo = [m for m in todo if not only or m[0] in only]
    bad = 0
    with ThreadPoolExecutor(int(os.environ.get("JOBS", os.cpu_count() or 1))) as pool:
        for caught, line in pool.map(run, todo):
            print(line, flush=True)
            bad += not caught
    print(f"{len(todo) - bad} of {len(todo)} planted bugs caught")
    sys.exit(1 if bad or not todo else 0)


main()
