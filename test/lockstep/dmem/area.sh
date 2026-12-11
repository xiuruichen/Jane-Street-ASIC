#!/usr/bin/env bash
# dmem_rings area (typ lib, yosys abc, same method as the coder area.sh) and slow-corner logic-only STA, N=2 and N=3.
# Usage: bash area.sh [sta]   Needs $PDK_ROOT; STA needs docker (librelane image). Reports in /tmp/dmem_sta.
set -euo pipefail
cd "$(dirname "$0")"
: "${PDK_ROOT:?source scripts/env.sh first}"
L=$PDK_ROOT/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lib
OUT=${STA_OUT:-/tmp/dmem_sta}; mkdir -p "$OUT"
printf 'set_driving_cell sg13cmos5l_buf_2\nset_load 0.03\n' > "$OUT/abc.constr"
for N in 2 3; do
  yosys -q -p "read_verilog -sv ../../../rtl/dmem_rings.sv; chparam -set N $N dmem_rings; hierarchy -check -top dmem_rings; synth -top dmem_rings; \
    dfflibmap -liberty $L/sg13cmos5l_stdcell_typ_1p20V_25C.lib; abc -liberty $L/sg13cmos5l_stdcell_typ_1p20V_25C.lib; opt_clean; \
    tee -o $OUT/area$N.txt stat -liberty $L/sg13cmos5l_stdcell_typ_1p20V_25C.lib" > /dev/null
  echo "N=$N $(grep -i 'chip area' $OUT/area$N.txt | head -1)  flops $(grep -c . /dev/null; grep -E 'dfrbpq|dfxbp|dff' $OUT/area$N.txt | awk '{s+=$1} END{print s}')"
  [ "${1:-}" = sta ] || continue
  yosys -q -p "read_verilog -sv ../../../rtl/dmem_rings.sv; chparam -set N $N dmem_rings; hierarchy -check -top dmem_rings; synth -flatten -top dmem_rings; \
    dfflibmap -liberty $L/sg13cmos5l_stdcell_slow_1p08V_125C.lib; abc -D 16670 -constr $OUT/abc.constr -liberty $L/sg13cmos5l_stdcell_slow_1p08V_125C.lib; opt_clean -purge; \
    hilomap -hicell sg13cmos5l_tiehi L_HI -locell sg13cmos5l_tielo L_LO; write_verilog -noattr -noexpr $OUT/n$N.v"
  cat > "$OUT/n$N.sdc" <<EOT
create_clock -name clk -period 16.67 [get_ports clk]
set_input_delay 0.8 -clock clk [lsearch -inline -all -not -exact [all_inputs] [get_ports clk]]
set_input_delay 5.5 -clock clk [get_ports ram_q*]
set_output_delay 0.8 -clock clk [all_outputs]
set_load 0.02 [all_outputs]
EOT
  cat > "$OUT/n$N.tcl" <<EOT
read_liberty /pdk/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_slow_1p08V_125C.lib
read_verilog /work/n$N.v
link_design dmem_rings
read_sdc /work/n$N.sdc
puts "==== ram_q (A_DOUT, 5.5 ns arrival) to any flop / output ===="
catch {report_checks -path_delay max -from [get_ports ram_q*] -group_path_count 1 -format full -digits 3}
puts "==== worst reg/input to ram_* outputs (DMEM address/data path) ===="
catch {report_checks -path_delay max -to [get_ports ram_*] -group_path_count 1 -format full -digits 3}
puts "==== worst overall ===="
report_checks -path_delay max -group_path_count 1 -format full -digits 3
report_wns
EOT
  docker run --rm -v "$OUT":/work -v "$PDK_ROOT":/pdk ghcr.io/librelane/librelane:3.1.0rc1 sta -no_init -exit /work/n$N.tcl > "$OUT/n$N.rpt" 2>&1 || { tail -20 "$OUT/n$N.rpt"; exit 1; }
  grep -E "^====|data arrival time|slack \(" "$OUT/n$N.rpt" | paste - - - - | sed 's/\t/ /g' | head -8
done
