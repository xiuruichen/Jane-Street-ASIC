#!/usr/bin/env bash
# Logic-only slow-corner STA of the CRC bank and the line coder (R7a), same approach as scripts/sta_engine.sh:
# yosys flat synth + abc against the SLOW lib (1.08 V, 125 C), then OpenSTA (docker librelane image), one run per
# module. Ideal clock, no wires or skew, abc gates (no resizer), inputs arrive 0.8 ns after the clock
# (assumption: engine decode/synchronizer flops would add to this), outputs required 0.8 ns before.
# Usage: sta.sh [period_ns] (default 16.67). Reports: $STA_OUT/<module>.rpt
set -euo pipefail
cd "$(dirname "$0")"
PERIOD=${1:-16.67}
: "${PDK_ROOT:?source scripts/env.sh first}"
OUT=${STA_OUT:-/tmp/sta_coder}
mkdir -p "$OUT"
STD=$PDK_ROOT/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_slow_1p08V_125C.lib
PERIOD_PS=$(python3 -c "print(int($PERIOD*1000))")
printf 'set_driving_cell sg13cmos5l_buf_2\nset_load 0.03\n' > "$OUT/abc.constr"
for M in crc_reg crc_core line_tx line_rx; do
  yosys -q -l "$OUT/$M.ylog" -p "read_verilog -sv ../../../rtl/$M.sv; hierarchy -check -top $M; synth -flatten -top $M; \
    dfflibmap -liberty $STD; abc -D $PERIOD_PS -constr $OUT/abc.constr -liberty $STD; opt_clean -purge; \
    hilomap -hicell sg13cmos5l_tiehi L_HI -locell sg13cmos5l_tielo L_LO; write_verilog -noattr -noexpr $OUT/$M.v"
  cat > "$OUT/$M.sdc" <<EOT
if {[llength [get_ports -quiet clk]]} { create_clock -name clk -period $PERIOD [get_ports clk] } else { create_clock -name clk -period $PERIOD }
set ins [all_inputs]
if {[llength [get_ports -quiet clk]]} { set ins [lsearch -inline -all -not -exact \$ins [get_ports clk]] }
set_input_delay 0.8 -clock clk \$ins
set_output_delay 0.8 -clock clk [all_outputs]
set_load 0.02 [all_outputs]
EOT
  cat > "$OUT/$M.tcl" <<EOT
read_liberty /pdk/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_slow_1p08V_125C.lib
read_verilog /work/$M.v
link_design $M
read_sdc /work/$M.sdc
puts "==== $M worst reg-to-reg ===="
catch {report_checks -path_delay max -from [all_registers -clock_pins] -to [all_registers -data_pins] -group_path_count 1 -format full -digits 3 -fields {fanout}}
puts "==== $M worst input-to-reg ===="
catch {report_checks -path_delay max -from [all_inputs] -to [all_registers -data_pins] -group_path_count 1 -format full -digits 3 -fields {fanout}}
puts "==== $M worst reg-to-output ===="
catch {report_checks -path_delay max -from [all_registers -clock_pins] -to [all_outputs] -group_path_count 1 -format full -digits 3}
puts "==== $M worst input-to-output ===="
catch {report_checks -path_delay max -from [all_inputs] -to [all_outputs] -group_path_count 1 -format full -digits 3}
report_wns
EOT
  docker run --rm -v "$OUT":/work -v "$PDK_ROOT":/pdk ghcr.io/librelane/librelane:3.1.0rc1 sta -no_init -exit /work/$M.tcl > "$OUT/$M.rpt" 2>&1 || { tail -30 "$OUT/$M.rpt"; exit 1; }
  echo "== $M (period $PERIOD ns)"; grep -E "^====|data arrival time|slack \(" "$OUT/$M.rpt" | paste - - - | head -8
done
