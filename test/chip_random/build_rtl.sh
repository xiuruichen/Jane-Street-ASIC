#!/bin/bash
# Builds the pin driver test/chip_random/replay.cpp around lyrebird_top.
#   build_rtl.sh RTL_DIR OUT_BIN OBJ_DIR
# RTL_DIR is a directory with the rtl/ layout (rtl/*.sv, rtl/sim/RM_*.sv): the repo's rtl/, or a planted-fault copy.
# Run inside WSL after `. scripts/env.sh`. Verilator log goes to OBJ_DIR.build.log.
set -eu
RTL=$1; OUT=$2; OBJ=$3
HERE=$(cd "$(dirname "$0")" && pwd)
SRCS=("$RTL/rtl/isa_pkg.sv")
for f in "$RTL"/rtl/*.sv; do
  case "$f" in *isa_pkg.sv) ;; *) SRCS+=("$f") ;; esac
done
SRCS+=("$RTL/rtl/sim/RM_IHPSG13_1P_512x32_c2_bm_bist.sv" "$RTL/rtl/sim/RM_IHPSG13_1P_256x32_c2_bm_bist.sv")
command -v verilator > /dev/null || { echo "build_rtl.sh: verilator is not on PATH, run '. scripts/env.sh' first" >&2; exit 1; }
rm -rf "$OBJ"
verilator --cc --exe --build -j 2 -O2 --x-assign fast --x-initial unique --no-timing \
  -Wno-fatal -Wno-lint -Wno-style -Wno-UNOPTFLAT -Wno-STMTDLY --top-module lyrebird_top --Mdir "$OBJ" \
  -CFLAGS '-O2 -DTOP=Vlyrebird_top -DTOP_H=\"Vlyrebird_top.h\"' \
  "${SRCS[@]}" "$HERE/replay.cpp" > "$OBJ.build.log" 2>&1 || { tail -40 "$OBJ.build.log" >&2; exit 1; }
cp "$OBJ/Vlyrebird_top" "$OUT"
echo "built $OUT"
