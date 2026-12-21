#!/usr/bin/env bash
# Planted bugs for crc_width.sby: each broken copy of host_eng_regs.sv must make the proof FAIL.
set -u
cd "$(dirname "$0")"
rc=0
plant() {  # $1 name, $2 sed expression
  d=work/crc_width_bug_$1
  rm -rf "$d"; mkdir -p "$d"
  sed "$2" ../rtl/host_eng_regs.sv > "$d/host_eng_regs.sv"
  cmp -s ../rtl/host_eng_regs.sv "$d/host_eng_regs.sv" && { echo "plant $1: sed changed nothing"; rc=1; return; }
  cp ../rtl/isa_pkg.sv f_crc_width.sv "$d/"
  sed "s#\.\./rtl/host_eng_regs.sv#host_eng_regs.sv#; s#\.\./rtl/isa_pkg.sv#isa_pkg.sv#" crc_width.sby > "$d/crc_width.sby"
  if (cd "$d" && sby -f -d run crc_width.sby >log.txt 2>&1); then
    echo "plant $1: proof still PASSES (bug not caught)"; rc=1
  elif grep -q "DONE (FAIL" "$d/log.txt"; then
    echo "plant $1: killed (proof fails as required)"
  else
    echo "plant $1: tool error, not a kill"; tail -5 "$d/log.txt"; rc=1
  fi
}
plant upper "s/w6 >= 6'd1 \&\& w6 <= 6'd32/w6 >= 6'd1 \&\& w6 <= 6'd33/"
plant lower "s/w6 >= 6'd1 \&\& w6 <= 6'd32/w6 <= 6'd32/"
plant novalid "s/assign sw_n   = we \& is_store \& ~running \& valid;/assign sw_n   = we \& is_store \& ~running;/"
plant bankb "s/ \&\& (!crc_bank || w6 <= 6'd16)//"
exit $rc
