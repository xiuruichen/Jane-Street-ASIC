#!/usr/bin/env bash
# Slow-corner static timing of one engine with its IMEM macro: the fetch path DOUT -> decode -> pc/JTAB mux ->
# A_ADDR (R3 review, fix round 1). Re-runnable:   scripts/sta_engine.sh [period_ns]   (default 16.67, the 60 MHz signoff clock)
#
# Flow: yosys synth + abc against the IHP sg13cmos5l SLOW lib (1.08 V, 125 C), then OpenSTA (the `sta` binary of the
# LibreLane docker image, no install needed) with the real macro liberty (RM_IHPSG13_1P_256x32, slow corner), so
# the macro's CLK->DOUT arc and A_ADDR setup come straight from its .lib. Needs $PDK_ROOT and docker.
# Caveats: ideal clock (no skew), no placement or wire parasitics, abc-mapped gates (the real flow adds
# resizing and repair_timing), IO delays below are assumptions for the top-level ports only. The number to read is
# the "slack" of the macro-to-macro path and the DOUT->A_ADDR delay minus the macro's clk-to-Q.
set -euo pipefail
cd "$(dirname "$0")/.."
PERIOD=${1:-16.67}
: "${PDK_ROOT:?source scripts/env.sh first}"
OUT=${STA_OUT:-/tmp/sta_engine}
mkdir -p "$OUT"
STD=$PDK_ROOT/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_slow_1p08V_125C.lib
SRAM=$PDK_ROOT/ihp-sg13cmos5l/libs.ref/sg13cmos5l_sram/lib/RM_IHPSG13_1P_256x32_c2_bm_bist_slow_1p08V_125C.lib
SRC="rtl/isa_pkg.sv rtl/engine.sv rtl/fetch.sv rtl/divider.sv rtl/crc_core.sv rtl/crc_reg.sv rtl/crc_actmux.sv rtl/line_cfg.sv rtl/line_tx.sv rtl/line_rx.sv rtl/fifo.sv rtl/fifo_tx2.sv rtl/shifter.sv rtl/rot16.sv rtl/alu_add.sv rtl/pin_spread.sv rtl/sel_dup.sv rtl/stubs/RM_IHPSG13_1P_256x32_c2_bm_bist.sv test/sta/sta_top.sv"
PERIOD_PS=$(python3 -c "print(int($PERIOD*1000))")
# abc maps for STA_ABC_PS (default 14000 ps, the A3 clock and the target of the R3 numbers) whatever STA period is
# checked: it sees the macro output as an ideal input at t = 0, so a looser target (the 16.67 ns clock) lets it recover
# area with slow structures and the macro-to-flop slack would then depend on abc noise, not on the RTL.
ABC_PS=${STA_ABC_PS:-14000}

# abc gets a driving cell and load so it buffers high-fanout nets and sizes gates (without them the netlist is
# unbuffered: decode nets of fanout 70+ on an _1 gate, which no real flow would leave)
# STA_ADDER=ks maps adders as Kogge-Stone (yosys `+/choices/kogge-stone.v`) instead of the default ripple/lookahead
if [ "${STA_ADDER:-}" = ks ]; then
  SYNTH="synth -flatten -top sta_top -run :fine; opt -fast -full; memory_map; opt -full; techmap -map +/techmap.v -map +/choices/kogge-stone.v; synth -top sta_top -run check:"
else
  SYNTH="synth -flatten -top sta_top"
fi
printf 'set_driving_cell sg13cmos5l_buf_2\nset_load 0.03\n' > "$OUT/abc.constr"
ABCCMD="abc -D $ABC_PS -constr $OUT/abc.constr -liberty $STD"
if [ "${STA_ABC_STRATEGY:-}" = "area0" ]; then   # the LibreLane "AREA 0" abc script, as scripts/rtl_synth.sh builds it
  D=$ABC_PS; B="balance"; RW="drw -l"; RWZ="drw -l -z"; RF="drf -l"; RFZ="drf -l -z"
  RESYN2="$B; $RW; $RF; $B; $RW; $RWZ; $B; $RFZ; $RWZ; $B"
  CH2="fraig_store; $B; fraig_store; $RESYN2; fraig_store; $RESYN2; fraig_store; $RESYN2; fraig_store; fraig_restore"
  printf '%s\n' "fx" "mfs" "strash" "$RF" "$RESYN2" "retime -D $D -M 5" "scleanup" "$CH2" \
    "amap -m -Q 0.1 -F 20 -A 20 -C 5000" "buffer -N 10" "upsize -D $D" "dnsize -D $D" > "$OUT/area0.abc"
  ABCCMD="abc -script $OUT/area0.abc -D $ABC_PS -constr $OUT/abc.constr -liberty $STD"
fi
yosys -q -l "$OUT/yosys.log" -p "read_verilog -sv $SRC; hierarchy -check -top sta_top; $SYNTH; \
  dfflibmap -liberty $STD; $ABCCMD; opt_clean -purge; hilomap -hicell sg13cmos5l_tiehi L_HI -locell sg13cmos5l_tielo L_LO; \
  tee -q -o $OUT/area.txt stat -liberty $STD; write_verilog -noattr -noexpr $OUT/net.v"
grep -i "chip area" "$OUT/area.txt" | head -1 || true

cat > "$OUT/constraints.sdc" <<EOF
create_clock -name clk -period $PERIOD [get_ports clk]
# the macro's clk->Q and A_ADDR setup come from its liberty; top-level inputs arrive from synchronizer flops
set_input_delay 0.8 -clock clk [get_ports {clear pins_in[*] irq_in[*] cfg_we cfg_addr[*] cfg_wdata[*] host_run host_halt host_step host_restart host_tx_push host_tx_din[*] host_rx_pop}]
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

# Slack floor (R4 ruling): logic-only slow-corner slack at 16.67 ns from the IMEM macro DOUT to any flop, and to the
# macro A_ADDR, must stay at or above STA_FLOOR (default 3.0 ns). Ideal clock, no wires: it is a logic budget, the
# floor keeps room for placement, skew and the wires the real flow adds. Enforced when STA_GATE=1 (CI).
slack_of() {  # $1 = section header substring
  awk -v h="$1" 'index($0,h){f=1} f && /slack \(/{print $1; exit}' "$OUT/sta.rpt"
}
S_FLOP=$(slack_of "macro DOUT -> any flop")
S_ADDR=$(slack_of "macro DOUT -> A_ADDR")
FLOOR=${STA_FLOOR:-3.0}
echo "sta: slack DOUT->flop ${S_FLOP} ns, DOUT->A_ADDR ${S_ADDR} ns at ${PERIOD} ns (floor ${FLOOR} ns)"
if [ "${STA_GATE:-0}" = 1 ]; then
  for s in "$S_FLOP" "$S_ADDR"; do
    [ -n "$s" ] || { echo "sta: could not parse a slack from the report" >&2; exit 1; }
    python3 -c "import sys; sys.exit(0 if float('$s') >= float('$FLOOR') else 1)" || { echo "sta: slack $s ns is below the floor $FLOOR ns" >&2; exit 1; }
  done
fi
