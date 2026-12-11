#!/usr/bin/env bash
# Slow-corner static timing of one engine with its IMEM macro: the fetch path DOUT -> decode -> pc/JTAB mux ->
# A_ADDR (R3 review, fix round 1). Re-runnable:   scripts/sta_engine.sh [period_ns]   (default 14, the A3 clock)
#
# Flow: yosys synth + abc against the IHP sg13cmos5l SLOW lib (1.08 V, 125 C), then OpenSTA (the `sta` binary of the
# LibreLane docker image, no install needed) with the real macro liberty (RM_IHPSG13_1P_256x32, slow corner), so
# the macro's CLK->DOUT arc and A_ADDR setup come straight from its .lib. Needs $PDK_ROOT and docker.
# Caveats: ideal clock (no skew), no placement or wire parasitics, abc-mapped gates (the real flow adds
# resizing and repair_timing), IO delays below are assumptions for the top-level ports only. The number to read is
# the "slack" of the macro-to-macro path and the DOUT->A_ADDR delay minus the macro's clk-to-Q.
set -euo pipefail
cd "$(dirname "$0")/.."
PERIOD=${1:-14}
: "${PDK_ROOT:?source scripts/env.sh first}"
OUT=${STA_OUT:-/tmp/sta_engine}
mkdir -p "$OUT"
STD=$PDK_ROOT/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_slow_1p08V_125C.lib
SRAM=$PDK_ROOT/ihp-sg13cmos5l/libs.ref/sg13cmos5l_sram/lib/RM_IHPSG13_1P_256x32_c2_bm_bist_slow_1p08V_125C.lib
SRC="rtl/isa_pkg.sv rtl/engine.sv rtl/fetch.sv rtl/divider.sv rtl/crc_bank.sv rtl/fifo.sv rtl/shifter.sv rtl/pin_spread.sv rtl/stubs/RM_IHPSG13_1P_256x32_c2_bm_bist.sv test/sta/sta_top.sv"
PERIOD_PS=$(python3 -c "print(int($PERIOD*1000))")

# abc gets a driving cell and load so it buffers high-fanout nets and sizes gates (without them the netlist is
# unbuffered: decode nets of fanout 70+ on an _1 gate, which no real flow would leave)
# STA_ADDER=ks maps adders as Kogge-Stone (yosys `+/choices/kogge-stone.v`) instead of the default ripple/lookahead
if [ "${STA_ADDER:-}" = ks ]; then
  SYNTH="synth -flatten -top sta_top -run :fine; opt -fast -full; memory_map; opt -full; techmap -map +/techmap.v -map +/choices/kogge-stone.v; synth -top sta_top -run check:"
else
  SYNTH="synth -flatten -top sta_top"
fi
printf 'set_driving_cell sg13cmos5l_buf_2\nset_load 0.03\n' > "$OUT/abc.constr"
yosys -q -l "$OUT/yosys.log" -p "read_verilog -sv $SRC; hierarchy -check -top sta_top; $SYNTH; \
  dfflibmap -liberty $STD; abc -D $PERIOD_PS -constr $OUT/abc.constr -liberty $STD; opt_clean -purge; hilomap -hicell sg13cmos5l_tiehi L_HI -locell sg13cmos5l_tielo L_LO; \
  tee -q -o $OUT/area.txt stat -liberty $STD; write_verilog -noattr -noexpr $OUT/net.v"
grep -i "chip area" "$OUT/area.txt" | head -1 || true

cat > "$OUT/constraints.sdc" <<EOF
create_clock -name clk -period $PERIOD [get_ports clk]
# the macro's clk->Q and A_ADDR setup come from its liberty; top-level inputs arrive from synchronizer flops
set_input_delay 0.8 -clock clk [get_ports {clear pins_in[*] irq_in[*] cfg_we cfg_addr[*] cfg_wdata[*] host_run host_halt host_step host_restart}]
set_output_delay 0.8 -clock clk [all_outputs]
set_load 0.02 [all_outputs]
EOF
cat > "$OUT/sta.tcl" <<EOF
read_liberty /pdk/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_slow_1p08V_125C.lib
read_liberty /pdk/ihp-sg13cmos5l/libs.ref/sg13cmos5l_sram/lib/RM_IHPSG13_1P_256x32_c2_bm_bist_slow_1p08V_125C.lib
read_verilog /work/net.v
link_design sta_top
read_sdc /work/constraints.sdc
puts "==== worst path overall (setup) ===="
report_checks -path_delay max -group_path_count 1 -format full -digits 3 -fields {fanout}
puts "==== macro DOUT -> A_ADDR (fetch loop), worst 3 ===="
report_checks -path_delay max -through [get_pins u_imem/A_DOUT[*]] -to [get_pins u_imem/A_ADDR[*]] -group_path_count 3 -unique_paths_to_endpoint -format full -digits 3 -fields {fanout}
puts "==== macro DOUT -> any flop D (decode, ALU, state), worst 3 ===="
report_checks -path_delay max -through [get_pins u_imem/A_DOUT[*]] -to [all_registers -data_pins] -group_path_count 3 -unique_paths_to_endpoint -format full -digits 3 -fields {fanout}
puts "==== worst slack summary ===="
report_wns
report_tns
EOF
docker run --rm -v "$OUT":/work -v "$PDK_ROOT":/pdk ghcr.io/librelane/librelane:3.1.0rc1 sta -no_init -exit /work/sta.tcl > "$OUT/sta.rpt" 2>&1 || { tail -30 "$OUT/sta.rpt"; exit 1; }
echo "report: $OUT/sta.rpt (period $PERIOD ns)"
