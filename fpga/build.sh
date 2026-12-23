#!/usr/bin/env bash
# Build fpga/out/cmod_a7.bit with the openXC7 tools. PREFIX is where toolchain-installer put them.
set -eo pipefail
cd "$(dirname "$0")/.."
PREFIX=${PREFIX:-$HOME/openxc7}
. "$PREFIX/export.sh"
set -u
PART=xc7a35tcpg236-1; OUT=fpga/out; mkdir -p "$OUT"
FREQ=${FREQ:-40}   # chip clock in MHz (place and route reached 41.6 MHz); 720 / FREQ must be a multiple of 1/8
SRC="src/isa_pkg.sv $(ls src/*.sv | grep -v isa_pkg | tr '\n' ' ') src/tt_um_lyrebird.v fpga/sram_bram.sv fpga/uart_spi_bridge.sv fpga/cmod_core.sv fpga/cmod_a7_top.sv"
yosys -q -l "$OUT/yosys.log" -p "read_verilog -sv -Isrc $SRC; chparam -set CLK_MHZ $FREQ cmod_a7_top; synth_xilinx -flatten -abc9 -arch xc7 -top cmod_a7_top; tee -o $OUT/stat.txt stat; write_json $OUT/top.json"
grep -E "LUT|FD|RAMB|CARRY" "$OUT/stat.txt"
NP=${NEXTPNR_XILINX_DIR:-$PREFIX}
if [ ! -f "$OUT/chipdb/xc7a35tcpg236.bin" ]; then
  mkdir -p "$OUT/chipdb"
  python3 "$NP/share/nextpnr/himbaechel/uarch/xilinx/gen/xilinx_gen.py" --xray "$PRJXRAY_DB_DIR/artix7" --device xc7a50t --bba "$OUT/chipdb/a.bba"
  "$NP/bin/bbasm" -l "$OUT/chipdb/a.bba" "$OUT/chipdb/xc7a35tcpg236.bin"; rm "$OUT/chipdb/a.bba"
fi
# Placement is random: try four seeds side by side and keep the fastest result. Fail if none meets FREQ.
for seed in 1 2 3 4; do
  nextpnr-xilinx --chipdb "$OUT/chipdb/xc7a35tcpg236.bin" --xdc fpga/cmod_a7.xdc --json "$OUT/top.json" --fasm "$OUT/seed$seed.fasm" \
    --freq "$FREQ" --seed "$seed" --timing-allow-fail > "$OUT/seed$seed.log" 2>&1 &
done
wait
best=$(for seed in 1 2 3 4; do
  echo "$(grep "Max frequency for clock 'clk'" "$OUT/seed$seed.log" | tail -1 | sed "s/.*'clk': \([0-9.]*\) MHz.*/\1/") $seed"
done | tee /dev/stderr | sort -g | tail -1)
mhz=${best% *}; seed=${best#* }
echo "best: seed $seed, ${mhz:-no result} MHz for a target of $FREQ MHz" | tee "$OUT/fmax.txt"
awk "BEGIN { exit !(${mhz:-0} >= $FREQ) }"
cp "$OUT/seed$seed.fasm" "$OUT/top.fasm"
fpga-as --prjxray_db_path="$PRJXRAY_DB_DIR/artix7" --part "$PART" "$OUT/top.fasm" > "$OUT/cmod_a7.bit"
ls -l "$OUT"/*.bit
