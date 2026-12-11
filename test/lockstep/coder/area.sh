#!/usr/bin/env bash
# Area of the CRC bank and the line coder at the flow's strategy (yosys synth without flatten, dfflibmap, abc
# -liberty typ, hierarchical stat; same method as scripts/rtl_synth.sh and R0/R3). Needs $PDK_ROOT and the built
# wrapper (make -C test/lockstep/coder). Usage: area.sh [out.json]. Prints per-module cell area (um2).
set -euo pipefail
cd "$(dirname "$0")"
: "${PDK_ROOT:?source scripts/env.sh first}"
OUT=${1:-/tmp/coder_area.json}
LIB=$PDK_ROOT/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_typ_1p20V_25C.lib
python3 gen_wrap.py build/coder_wrap.sv
yosys -q -p "read_verilog -sv ../../../rtl/crc_reg.sv ../../../rtl/crc_core.sv ../../../rtl/crc_actmux.sv ../../../rtl/line_tx.sv ../../../rtl/line_rx.sv cfg_store.sv build/coder_wrap.sv; \
  hierarchy -check -top coder_wrap; synth -top coder_wrap; dfflibmap -liberty $LIB; abc -liberty $LIB; opt_clean; \
  tee -q -o $OUT stat -liberty $LIB -json -top coder_wrap"
python3 - "$OUT" <<'PY'
import json, sys
mods = json.load(open(sys.argv[1]))["modules"]
for name, m in sorted(mods.items()):
    print(f"{name.lstrip(chr(92)):12s} area {float(m.get('area', 0)):10.0f} um2  cells {m.get('num_cells', 0)}")
PY
