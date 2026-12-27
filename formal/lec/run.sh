#!/bin/bash
# Prove that the final routed netlist equals the RTL. See README.md.
# usage: run.sh NETLIST CHECKOUT STDCELL OUTDIR [prove|sat|controls]...   (default: all three)
#   NETLIST   the netlist of the build to submit (tt_submission/tt_um_lyrebird.v)
#   CHECKOUT  a checkout of the commit that was laid out
#   STDCELL   ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell of the PDK of that run
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
netlist=$(realpath "$1"); checkout=$(realpath "$2"); export STDCELL=$(realpath "$3")
mkdir -p "$4"; out=$(realpath "$4"); shift 4
steps=${*:-prove sat controls}
export SRC=$checkout/src
want=${NETLIST_SHA256-a74e8d4616443ff830475f4fa19f88fa6e8b9849b1279dffc7cae9f998abd719}
echo "$want  $netlist" | sha256sum -c -
sha256sum "$STDCELL"/verilog/sg13cmos5l_{stdcell,udp}.v

files=$(sed -n 's/^    - "\(.*\)"/\1/p' "$checkout/info.yaml" | sed "s|^|$SRC/|" | tr '\n' ' ')
[ -n "$files" ]
mkdir -p "$out"/{gate,yosys,slang,zero,free,slang_free}
quiet() { grep -v 'Replacing memory' || true; }
echo "== RTL ($(git -C "$checkout" rev-parse --short HEAD 2>/dev/null || echo 'no git')): $(wc -w <<< "$files") files, read twice"
yosys -q -l "$out/yosys/gold.log" -p "read_verilog -sv $files; script $here/gold.ys; write_json $out/yosys/gold.json" 2>&1 | quiet
yosys -q -m slang -l "$out/slang/gold.log" \
  -p "read_slang --top tt_um_lyrebird $files; script $here/gold.ys; write_json $out/slang/gold.json" 2>&1 | quiet
echo "== netlist"
bash "$here/gate.sh" "$netlist" "$out/gate"
iverilog -g2012 -o "$out/gate/tb" "$out/gate/cells.v" "$here/ihp_mux.v" "$out/gate/cells_tb.v"
vvp -n "$out/gate/tb" | tee "$out/gate/tb.log"
grep -q '^CELLS OK' "$out/gate/tb.log"

prove() { # folder, front end, x mode, label
  echo "== $4"
  python3 -I "$here/miter.py" "$out/$2/gold.json" "$out/gate/gate.json" "$here/state_map.json" "$out/$1" --x "$3"
  python3 -I "$here/prove.py" "$out/$1" "$4"
}
for s in $steps; do
  case $s in
    prove)
      prove zero yosys 0 "RTL read by Yosys, undefined values read as 0"
      prove free yosys defined "RTL read by Yosys, undefined values free, conditions of README.md"
      prove slang_free slang defined "RTL read by slang, undefined values free, conditions of README.md" ;;
    sat)
      echo "== second solver, RTL read by Yosys, undefined values read as 0"
      python3 -I "$here/sat.py" "$out/yosys/gold.json" "$out/gate/gate.json" "$here/state_map.json" "$out" --x 0 --jobs "$(nproc)" ;;
    controls)
      echo "== planted faults"
      python3 -I "$here/controls.py" "$netlist" "$out/yosys/gold.json" "$out" bash "$here/gate.sh" ;;
    *) echo "unknown step $s" >&2; exit 2 ;;
  esac
done
