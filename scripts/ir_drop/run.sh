#!/usr/bin/env bash
# usage: scripts/ir_drop/run.sh RUN_DIR SRAM_LIB_DIR WORK_DIR
#   RUN_DIR       runs/wokwi of a gds run (artifact GDS_logs)
#   SRAM_LIB_DIR  <pdk>/ihp-sg13cmos5l/libs.ref/sg13cmos5l_sram/lib
# Needs docker, and Python with numpy and scipy (PYTHON overrides the interpreter).
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); run=$1; sram=$2; work=$3
mkdir -p "$work/lib"; work=$(cd "$work" && pwd)
cp "$run"/final/odb/*.odb "$work/final.odb"
cp "$run"/final/sdc/*.sdc "$work/final.sdc"
cp "$run"/final/spef/nom/*.spef "$work/final.spef"
cp "$here"/../../src/lib/*fast*.lib "$sram"/RM_IHPSG13_1P_{256,512}x32_c2_bm_bist_fast_1p32V_m55C.lib "$work/lib/"
cp "$here"/{extract.py,power.tcl} "$work/"
or() { docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$work:/w" -w /w ghcr.io/librelane/librelane:3.1.0rc1 openroad -exit "$@"; }
or -python extract.py > "$work/extract.log" 2>&1 & a=$!
or power.tcl > "$work/power.log" 2>&1 & b=$!
wait $a || { tail -20 "$work/extract.log"; exit 1; }
wait $b || { tail -20 "$work/power.log"; exit 1; }
"${PYTHON:-python3}" "$here/solve.py" "$work/grid.json" 1.32 "flow default=$work/power_default.txt" "every signal, every clock=$work/power_all.txt"
