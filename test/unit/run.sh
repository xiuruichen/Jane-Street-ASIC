#!/usr/bin/env bash
# Unit tests of single RTL modules (Verilator --binary --timing, no cocotb). Exits non-zero on any failure.
# Usage: test/unit/run.sh   (needs verilator >= 5.020)
set -euo pipefail
cd "$(dirname "$0")"
OUT=${TMPDIR:-/tmp}/polyglot_unit.$$
mkdir -p "$OUT"
for tb in tb_shifter tb_rot16; do
  verilator --binary --timing -Wno-fatal -Wno-lint -Wno-style --top-module "$tb" --Mdir "$OUT/$tb" -j 2 \
    "../../rtl/${tb#tb_}.sv" "$tb.sv" >"$OUT/$tb.log" 2>&1 || { cat "$OUT/$tb.log"; exit 1; }
  "$OUT/$tb/V$tb" | tee "$OUT/$tb.out"
  grep -q PASS "$OUT/$tb.out"
done
rm -rf "$OUT"
