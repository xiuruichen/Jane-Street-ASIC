#!/usr/bin/env bash
# Builds the RTL replay simulator that blind_run.py takes as --sim, from the sources of the checkout this file is in.
#   scripts/challenge/blind/build_replay.sh OUT_DIR      -> OUT_DIR/rtlsim
set -euo pipefail
out=$(mkdir -p "$1" && cd "$1" && pwd)
cd "$(dirname "$0")/../../.."
top=tt_um_lyrebird
verilator --cc --exe --build -j "${JOBS:-2}" -O3 --x-assign unique --x-initial unique --timescale 1ns/1ps -DFUNCTIONAL \
  --no-timing -Wno-fatal -Wno-lint -Wno-style -Wno-UNOPTFLAT -Wno-STMTDLY --top-module $top \
  -CFLAGS "-O2 -DTOP=V$top -DTOP_H=\\\"V$top.h\\\"" --Mdir "$out/obj" \
  src/isa_pkg.sv $(ls src/*.sv | grep -v isa_pkg) src/$top.v \
  test/sram_model/RM_IHPSG13_1P_256x32_c2_bm_bist.v test/sram_model/RM_IHPSG13_1P_core_behavioral_bm_bist.v \
  rtl/sim/RM_IHPSG13_1P_512x32_c2_bm_bist.sv "$PWD/test/gl/replay.cpp" > "$out/build.log" 2>&1 || { tail -20 "$out/build.log"; exit 1; }
cp "$out/obj/V$top" "$out/rtlsim"
echo "$out/rtlsim"
