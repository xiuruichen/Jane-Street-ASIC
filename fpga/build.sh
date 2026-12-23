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
nextpnr-xilinx --chipdb "$OUT/chipdb/xc7a35tcpg236.bin" --xdc fpga/cmod_a7.xdc --json "$OUT/top.json" --fasm "$OUT/top.fasm" \
  --freq "$FREQ" 2>&1 | tee "$OUT/pnr.log" | grep -E "Max frequency|ERROR|Warning: Max" || true
test -s "$OUT/top.fasm"
fpga-as --prjxray_db_path="$PRJXRAY_DB_DIR/artix7" --part "$PART" "$OUT/top.fasm" > "$OUT/cmod_a7.bit"
ls -l "$OUT"/*.bit
