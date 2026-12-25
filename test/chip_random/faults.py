"""Planted faults: does each campaign notice a broken chip?

Every fault is one text replacement in a copy of the RTL (the repo's rtl/ is only read). The replaced text must occur
exactly once, else the program stops. Each copy is built and run on the same seeds until the checks have seen it or the
seeds are used up. Lockstep and scoreboard are listed separately.

usage: faults.py WORK_DIR [NAME ...] [--json FILE]      without names: all faults
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from campaign1 import cases, verdict  # noqa: E402
from directed import cases as directed_cases  # noqa: E402
from isolation import run_pair  # noqa: E402

RTL = HERE.parents[1] / "rtl"
SEEDS = 8           # campaign 1 seeds per fault (0-7, contains two double-writer cases), see --seeds
PAIRS = 24          # campaign 2 pairs per leak, see --pairs
# Faults that no traffic through the pins should show. Listed as such, and a catch is reported as an error.
HIDDEN = {
    "control": "the unchanged chip on the same seeds: a catch would be a false alarm",
    "leak_control": "the unchanged chip on the same pairs: a catch would be a false alarm",
    "spi_stale_word": "results of an ended read arrive within a few clks; the header of the next frame takes at least 32",
    "fetch_after_write": "the host can only write to a halted engine, and starting it takes another frame",
}

# name: (file, old text, new text)
FAULTS = {
    "control": ("sync2.sv", "      q  <= s1;", "      q  <= s1;"),
    "ring_full": ("dmem_rings.sv", "rxa_ring = size_r != 0 && rxc_q[e] < size_r;",
                  "rxa_ring = size_r != 0 && rxc_q[e] <= size_r;"),
    "ring_wrap": ("dmem_rings.sv", "inc = ({1'b0, i} + 10'd1 == sz) ?", "inc = ({1'b0, i} + 10'd2 == sz) ?"),
    "ring_peek": ("dmem_rings.sv", "((hi >= size_r) ?", "((hi > size_r) ?"),
    "ring_commit": ("dmem_rings.sv", "if (commit_rx[k] && rxc_a[k] != 0) begin",
                    "if (commit_rx[k] && rxc_a[k] != 0 && !(rx_act && use_rx)) begin"),
    "ring_priority": ("dmem_rings.sv", "prio_a[e] = ~prio_r[e];", "prio_a[e] = prio_r[e];"),
    "fifo_two_writers": ("fifo_tx2.sv", "mem[a_ok ? wr_q + PW'(1) : wr_q] <= din_b", "mem[wr_q] <= din_b"),
    "spi_partial_word": ("host_spi.sv", "acc_n = 32'd0; wb_n = 2'd0; wdone_n", "acc_n = 32'd0; wdone_n"),
    "spi_commit_early": ("host_spi.sv", "if (dstart_q && cmd_q == C_RXPOP && cur_q == CUR_OK) commit_c",
                         "if (cmd_q == C_RXPOP && cur_q == CUR_OK) commit_c"),
    "spi_stale_word": ("host_spi.sv", "take_pop  = latch & take_cmd & (discard_q == 3'd0) & rd_valid;",
                       "take_pop  = latch & take_cmd & rd_valid;"),
    "chip_irq_order": ("chip.sv", "(irq_flags | irq_set_all) & ~(irq_clr_all | irq_flags_clr);",
                       "(irq_flags & ~(irq_clr_all | irq_flags_clr)) | irq_set_all;"),
    "chip_chain_word": ("chip.sv", ".chain_tx_din(tx_land[e] ? dmem_q : chain_w)",
                        ".chain_tx_din(tx_chain[e] | tx_land[e] ? dmem_q : chain_w)"),
    "sync_one_flop": ("sync2.sv", "      q  <= s1;", "      q  <= d;"),
    "fetch_wrap_top": ("fetch.sv", "pc_q == wrap_top)", "pc_q[6:0] == wrap_top[6:0])"),
    "fetch_after_write": ("fetch.sv", "else if (imem_wr)  blk_q <= 2'd2;", "else if (imem_wr)  blk_q <= 2'd0;"),
    "fetch_restart": ("fetch.sv", "else if (restart)  blk_q <= 2'd1;", "else if (restart)  blk_q <= 2'd0;"),
    "fetch_pc_wrap": ("fetch.sv", "wrap_bottom : pc_q + AW'(1);",
                      "wrap_bottom : (pc_q == '1 ? pc_q : pc_q + AW'(1));"),
}
# engine 0 reaches engine 1
LEAKS = {
    "leak_control": ("sync2.sv", "      q  <= s1;", "      q  <= s1;"),
    "leak_slot_blocked": ("dmem_rings.sv", "txa_rd = size_t != 0 && txc_q[e] != 0 && room_e;",
                          "txa_rd = size_t != 0 && txc_q[e] != 0 && room_e && !(e == 2'd1 && rx_ne[0]);"),
    "leak_priority": ("dmem_rings.sv", "prio_a[e] = ~prio_r[e];", "prio_a = ~prio_r;"),
    "leak_ring_word": ("dmem_rings.sv", "tx_land_a[k] = rdp_v_q && (rdp_e_q == 2'(k));", "tx_land_a[k] = rdp_v_q;"),
    "leak_ring_region": ("dmem_rings.sv", "en_a = 1; we_a = 1; addr_a = rx_base[e*9 +: 9] + rxt_q[e];",
                         "en_a = 1; we_a = 1; addr_a = (rx_base[e*9 +: 9] + rxt_q[e]) | {1'b1, 8'd0};"),
    "leak_restart": ("chip.sv", "assign flush_tx[k] = h_restart[k] | host_restart[k];",
                     "assign flush_tx[k] = |h_restart | (|host_restart);"),
    "leak_pins": ("chip.sv", ".pins_in(pin_in_s | pin_fb)",
                  ".pins_in(pin_in_s | pin_fb | (e == 1 ? {8'd0, eng_cout[3:0], 4'd0} : 16'd0))"),
}


def build(work: Path, name: str, change: tuple[str, str, str]) -> Path:
    """Copy rtl/, plant one fault, build it and return the binary. The copy and the objects are deleted afterwards."""
    d = work / name
    shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(RTL, d / "rtl")
    fname, old, new = change
    f = d / "rtl" / fname
    text = f.read_text()
    if text.count(old) != 1:
        raise SystemExit(f"{name}: text found {text.count(old)} times in {fname}")
    f.write_text(text.replace(old, new))
    subprocess.run(["bash", str(HERE / "build_rtl.sh"), str(d), str(work / f"vsim_{name}"), str(d / "obj")], check=True,
                   stdout=subprocess.DEVNULL)
    shutil.rmtree(d)
    return work / f"vsim_{name}"


def try_fault(binary: Path, name: str, seeds: int) -> dict:
    """First case in which each check fails, or None."""
    res = dict(name=name, lockstep=None, scoreboard=None)

    def stream():
        yield from directed_cases(4, 200)
        for seed in range(seeds):
            yield from cases(seed, 60, 150)

    for case in stream():
        n, _, bad, _ = verdict(binary, case)
        where = f"{case.name}{case.seed}"
        if n and not res["lockstep"]:
            res["lockstep"] = where
        if bad and not res["scoreboard"]:
            res["scoreboard"] = where
        if res["lockstep"] and res["scoreboard"]:
            break
    return res


def try_leak(binary: Path, name: str, pairs: int) -> dict:
    caught = [s for s in range(pairs) if run_pair(binary, s, 100, model=False)[0]["leak"]]
    return dict(name=name, pairs=pairs, pairs_that_show_it=len(caught), first=caught[0] if caught else None)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("work", type=Path)
    ap.add_argument("names", nargs="*")
    ap.add_argument("--json", default=None)
    ap.add_argument("--seeds", type=int, default=SEEDS)
    ap.add_argument("--pairs", type=int, default=PAIRS)
    ap.add_argument("--list", action="store_true", help="print the names as a JSON list and stop")
    a = ap.parse_args()
    if a.list:
        print(json.dumps([*FAULTS, *LEAKS]))
        return 0
    a.work.mkdir(parents=True, exist_ok=True)
    rows = []
    for name in a.names or [*FAULTS, *LEAKS]:
        leak = name in LEAKS
        binary = build(a.work, name, (LEAKS if leak else FAULTS)[name])
        rows.append(try_leak(binary, name, a.pairs) if leak else try_fault(binary, name, a.seeds))
        rows[-1]["hidden"] = HIDDEN.get(name)
        binary.unlink()
        print(json.dumps(rows[-1]), flush=True)
    caught = {r["name"] for r in rows if r.get("lockstep") or r.get("scoreboard") or r.get("pairs_that_show_it")}
    missed = [r["name"] for r in rows if r["name"] not in caught]
    print(f"{len(rows)} planted, {len(caught)} caught, missed: {missed}")
    if a.json:
        Path(a.json).write_text(json.dumps(rows, indent=1) + "\n")
    return 1 if set(missed) != {r["name"] for r in rows} & set(HIDDEN) else 0


if __name__ == "__main__":
    sys.exit(main())
