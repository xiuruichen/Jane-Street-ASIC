#!/bin/bash
# gate.sh NETLIST OUTDIR: checks the raw netlist file and reduces it to gates and flops (OUTDIR/gate.json).
# Needs STDCELL (the standard-cell folder of the PDK) and SRC (src/ of the commit that was laid out).
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
python3 -I "$here/cells.py" "$1" "$STDCELL/verilog/sg13cmos5l_stdcell.v" "$STDCELL/verilog/sg13cmos5l_udp.v" \
  "$STDCELL/lib/sg13cmos5l_stdcell_typ_1p20V_25C.lib" "$2"
yosys -q -l "$2/gate.log" -p "read_verilog -lib $SRC/sram_bb.v; read_verilog $2/cells.v $here/ihp_mux.v $1;
  hierarchy -check -top tt_um_lyrebird; check -assert; proc; flatten; techmap; simplemap; check -assert;
  write_json $2/gate.json" 2>&1 | { grep -v '^Warning: Replacing memory' || true; }
