#!/usr/bin/env bash
# Yosys smoke + hierarchical area stat for rtl/. Usage: scripts/rtl_synth.sh [out.json]   (needs $PDK_ROOT)
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=${1:-/tmp/rtl_stat.json}
LIB=$PDK_ROOT/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_typ_1p20V_25C.lib
SRC="rtl/isa_pkg.sv $(ls rtl/*.sv | grep -v isa_pkg | tr "\n" " ") rtl/stubs/*.sv"
# ABC_STRATEGY=area0 maps with the LibreLane "AREA 0" abc script (librelane construct_abc_script.py: fx, mfs, strash,
# refactor, resyn2, retime, scleanup, choice2, amap, then buffer/upsize/dnsize with D = clock period in ps).
# Default is plain "abc -liberty". The two numbers differ; the report quotes both.
if [ "${ABC_STRATEGY:-}" = "area0" ]; then
  D=${ABC_D:-16670}; FO=${ABC_FANOUT:-10}
  B="balance"; RW="drw -l"; RWZ="drw -l -z"; RF="drf -l"; RFZ="drf -l -z"
  RESYN2="$B; $RW; $RF; $B; $RW; $RWZ; $B; $RFZ; $RWZ; $B"
  CHOICE2="fraig_store; $B; fraig_store; $RESYN2; fraig_store; $RESYN2; fraig_store; $RESYN2; fraig_store; fraig_restore"
  ABCS=$(mktemp --suffix=.abc)
  printf '%s\n' "fx" "mfs" "strash" "$RF" "$RESYN2" "retime -D $D -M 5" "scleanup" "$CHOICE2" \
    "amap -m -Q 0.1 -F 20 -A 20 -C 5000" "buffer -N $FO" "upsize -D $D" "dnsize -D $D" > "$ABCS"
  ABCCMD="abc -script $ABCS -liberty $LIB -D $D"
else
  ABCCMD="abc -liberty $LIB"
fi
EXPORT=""
if [ -n "${2:-}" ]; then
  EXPORT="; write_verilog -noattr -noexpr -nodec $2"
fi
yosys -q -p "read_verilog -sv $SRC; hierarchy -check -top polyglot_top; synth -top polyglot_top; dfflibmap -liberty $LIB; $ABCCMD; opt_clean; tee -q -o $OUT stat -liberty $LIB -json -top polyglot_top$EXPORT"
echo "yosys ok (${ABC_STRATEGY:-plain abc}), stat in $OUT"
