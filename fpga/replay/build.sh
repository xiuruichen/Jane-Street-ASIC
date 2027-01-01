#!/usr/bin/env bash
# build.sh NETLIST: fpga/replay/out/$TOP.bit, the netlist of the final layout for an Artix-7 200T. TOP=acorn_top (the
# default) is the replay harness, TOP=acorn_live is the chip wired to the board's flash memory. Made with the openXC7
# tools. PREFIX is where toolchain-installer put them.
set -eo pipefail
NETLIST=$(realpath "$1")
cd "$(dirname "$0")/../.."
PREFIX=${PREFIX:-$HOME/openxc7}
. "$PREFIX/export.sh"
set -u
TOP=${TOP:-acorn_top}; XDC=$([ "$TOP" = acorn_top ] && echo acorn || echo "$TOP").xdc
PART=xc7a200tfbg484-3; FREQ=${FREQ:-40}; OUT=fpga/replay/out; mkdir -p "$OUT"   # FREQ must divide 720
CPB=$(python3 -c "f=$FREQ*1e6/2.5e6; assert f == int(f); print(int(f))")        # 2.5 Mbaud
DIV=$((720 / FREQ)); [ $((DIV * FREQ)) = 720 ]
# The standard cells take their function from the PDK's liberty file; the three memory macros become block RAM.
yosys -q -l "$OUT/yosys.log" -p "read_liberty -ignore_miss_func src/lib/sg13cmos5l_stdcell_typ_1p20V_25C.lib; read_verilog $NETLIST;
  read_verilog -sv fpga/sram_bram.sv fpga/uart_spi_bridge.sv fpga/replay/replay_core.sv fpga/replay/$TOP.sv;
  chparam -set CLK_DIV $DIV -set CLKS_PER_BIT $CPB $TOP;
  synth_xilinx -flatten -abc9 -arch xc7 -top $TOP; tee -o $OUT/stat.txt stat; write_json $OUT/top.json"
grep -E "LUT|FD|RAMB|CARRY|MMCM|BUF" "$OUT/stat.txt"
NP=${NEXTPNR_XILINX_DIR:-$PREFIX}
DB=${CHIPDB:-$OUT/chipdb}/xc7a200tfbg484.bin
if [ ! -f "$DB" ]; then
  mkdir -p "$(dirname "$DB")"
  python3 "$NP/share/nextpnr/himbaechel/uarch/xilinx/gen/xilinx_gen.py" --xray "$PRJXRAY_DB_DIR/artix7" --device xc7a200t --bba "$DB.bba"
  "$NP/bin/bbasm" -l "$DB.bba" "$DB"; rm "$DB.bba"
fi
for seed in ${SEEDS:-1 2 3}; do
  nextpnr-xilinx --chipdb "$DB" --xdc "fpga/replay/$XDC" --json "$OUT/top.json" --fasm "$OUT/seed$seed.fasm" \
    --freq "$FREQ" --seed "$seed" --timing-allow-fail > "$OUT/seed$seed.log" 2>&1 &
done
wait
tail -n 25 "$OUT"/seed*.log
# A seed counts only if every clock meets the target.
best=$(for seed in ${SEEDS:-1 2 3}; do
  echo "$(grep "Max frequency for clock" "$OUT/seed$seed.log" | tail -2 | sed "s/.*': \([0-9.]*\) MHz.*/\1/" | sort -g | head -1) $seed"
done | tee /dev/stderr | sort -g | tail -1)
mhz=${best% *}; seed=${best#* }
echo "best: seed $seed, ${mhz:-no result} MHz for a target of $FREQ MHz" | tee "$OUT/fmax.txt"
awk "BEGIN { exit !(${mhz:-0} >= $FREQ) }"
fpga-as --prjxray_db_path="$PRJXRAY_DB_DIR/artix7" --part "$PART" "$OUT/seed$seed.fasm" > "$OUT/$TOP.bit"
sha256sum "$NETLIST" "$OUT/$TOP.bit" | tee "$OUT/sha256.txt"
