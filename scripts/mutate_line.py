#!/usr/bin/env python3
"""Planted bugs in the engine's CRC / line-coder wiring (engine-coder lane).

Each mutation is an exact one-place RTL replacement. For each one: apply, rebuild the Verilator process, run the
chip-level LINE lockstep (test/lockstep/test_line_chip.py, directed tests) and expect a FAIL ("killed"). The file is
restored from memory in a `finally` block. A survivor is a gap in the tests: add a test, never delete the mutation.

Usage (repo root, env sourced, venv active; run in a tree where no other lockstep run is going):
  python3 scripts/mutate_line.py [--only 1,4] [--check]
Exit status 1 when any mutation survived or a patch no longer applies.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mutate import ROOT, Mutation as M, build, failed, failed_test, sh  # noqa: E402

TEST = "test/lockstep/test_line_chip.py"
E, D = "rtl/engine.sv", "rtl/divider.sv"

MUTATIONS = [
    M("resync old formula", "RESYNC loads period/2 for every period (the pre-ruling rule, no 128 offset)", D,
      [("(period > 25'd256) ? (period[24:1] + 24'd128) : 24'd0", "period[24:1]")]),
    M("resync half period at small periods", "P <= 256 loads period/2 instead of 0", D,
      [("(period > 25'd256) ? (period[24:1] + 24'd128) : 24'd0", "(period > 25'd256) ? (period[24:1] + 24'd128) : period[24:1]")]),
    M("resync clk ticks", "the divider still ticks on a resync clk", D,
      [("assign tick   = run && hit && !resync_edge;", "assign tick   = run && hit;")]),
    M("CRC absorbs newest first", "pending bit index counts from the top of the buffer", E,
      [("assign abs_idx     = 5'(ltx_cnt_w - cp_cnt_q);", "assign abs_idx     = 5'(ltx_cnt_w - 6'd1);")]),
    M("CRC lost-bit skid off", "a pending bit that left the buffer is read from the wrong place", E,
      [("assign abs_bit     = lost ? front_q : ltx_buf_w[abs_idx];", "assign abs_bit     = ltx_buf_w[abs_idx];")]),
    M("observer ops never stall", "CRC RESET/EMIT/JMP CRC_OK/IN CRC run with bits pending", E,
      [("assign obs_stall      = obs_hit && cp_cnt_q != 6'd0;", "assign obs_stall      = 1'b0;")]),
    M("OUT LINE feeds CRC without enable", "pending count ignores crc_en", E,
      [("assign tx_feed_crc = adv && is_out && out_dst == isa_pkg::OUTDST_LINE && crc_en_q;",
        "assign tx_feed_crc = adv && is_out && out_dst == isa_pkg::OUTDST_LINE;")]),
    M("pending count one short", "OUT LINE n adds n-1 bits to the CRC", E,
      [("(tx_feed_crc ? n6 : 6'd0)", "(tx_feed_crc ? n6 - 6'd1 : 6'd0)")]),
    M("RX bit feeds CRC without enable", "decoded RX bits tap the CRC while disabled", E,
      [("assign rx_feed     = rx_dec_valid && crc_en_eff;", "assign rx_feed     = rx_dec_valid;")]),
    M("bank A register steps for bank B", "the step enable of bank A ignores the bank select", E,
      [(".st(crc_stp && !crc_bank_q)", ".st(crc_stp)")]),
    M("line does not override side-set", "pin priority line > side > OUT/SET broken", E,
      [("assign chip_out = (c_pre & ~c_lm) | c_lv;", "assign chip_out = c_pre | c_lv;")]),
    M("line force release ignores the flag", "Hi-Z release even without release_oe", E,
      [("assign ltx_rel_w = ltx_force_act && lc_force_q[3];", "assign ltx_rel_w = ltx_force_act;")]),
    M("IN LINE stall off by one", "IN LINE n pops with n-1 bits available", E,
      [("&& rx_cnt_w < n6;", "&& rx_cnt_w + 6'd1 < n6;")]),
    M("OUT LINE room off by one", "OUT LINE n stalls only when n exceeds room + 1", E,
      [("&& n6 > ltx_room;", "&& n6 > ltx_room + 6'd1;")]),
    M("EMIT room off by one", "CRC EMIT overflows the TX buffer by one", E,
      [("assign emit_over      = crc_width_w > ltx_room;", "assign emit_over      = crc_width_w > ltx_room + 6'd1;")]),
    M("LRX_AVAIL cond wrong", "cond 19 true when empty", E,
      [("isa_pkg::COND_LRX_AVAIL:     cond_t = rx_cnt_w != 6'd0;", "isa_pkg::COND_LRX_AVAIL:     cond_t = rx_cnt_w == 6'd0;")]),
    M("host CODER_TX write ignored in rebuild", "line rebuild uses the pre-write config", E,
      [(".reb_tx(st_ctx ? cfg_wdata[10:0] : coder_tx_cfg)", ".reb_tx(coder_tx_cfg)")]),
    M("front skid never loads", "front_q stuck at 0", E,
      [("front_q  <= (ltx_cnt_w == 6'd0) ? (tx_push_en && tx_push_data[0]) : ltx_buf_w[0];", "front_q  <= 1'b0;")]),
]


def run_one(i: int, mut: M) -> dict:
    path = ROOT / mut.file
    original = path.read_text()
    text = original
    for old, new in mut.edits:
        if text.count(old) != 1:
            raise RuntimeError(f"mutation {i} '{mut.name}': patch text occurs {text.count(old)} times in {mut.file}: {old!r}")
        text = text.replace(old, new)
    res = {"i": i, "name": mut.name, "killed": False, "by": ""}
    try:
        path.write_text(text)
        build()
        r = sh([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", TEST, "-k", "not random"],
               {"HYPOTHESIS_PROFILE": "ci"}, 1500)
        if failed(r):
            res.update(killed=True, by=failed_test(r.stdout) or "collection/other")
    finally:
        path.write_text(original)
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    sel = {int(x) for x in a.only.split(",") if x}
    bad = 0
    for i, m in enumerate(MUTATIONS, 1):
        if sel and i not in sel:
            continue
        if a.check:
            t = (ROOT / m.file).read_text()
            for old, _ in m.edits:
                if t.count(old) != 1:
                    print(f"{i} {m.name}: patch text occurs {t.count(old)} times"); bad += 1
            continue
        r = run_one(i, m)
        print(f"{i:2d} {'killed ' if r['killed'] else 'SURVIVED'} {r['name']}  {r['by']}", flush=True)
        bad += not r["killed"]
    if not a.check:
        build()   # leave a clean build
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
