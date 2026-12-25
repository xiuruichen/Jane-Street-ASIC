#!/bin/bash
# Replays a real host session through the isolation proof's testbench (f_join.sv), for each engine as K. See formal.md.
set -e
cd "$(dirname "$0")"
mkdir -p work
PY=${PYTHON:-python3}
for k in 0 1; do
  def=""; [ $k = 1 ] && def="-DF_K1 -CFLAGS -DF_K1"
  verilator --cc --exe --build -j 2 --top-module f_join --Mdir work/k$k --assert --coverage-user --public-flat-rw $def \
    --x-initial unique --x-assign unique -Wno-fatal -Wno-lint -Wno-style -CFLAGS -O2 -I.. -o sim \
    ../../rtl/isa_pkg.sv $(ls ../../rtl/*.sv | grep -v isa_pkg) ../../rtl/sim/RM_IHPSG13_1P_*.sv ../f_join.sv main.cpp > work/k$k.log 2>&1 || { tail -30 work/k$k.log; exit 1; }
  $PY trace.py $k work/k$k/trace.txt
  for s in 1 2 3; do work/k$k/sim work/k$k/trace.txt $s $((s * 7)); done
  $PY - <<'EOF'
import re, sys
hits = {}
for line in open("work/coverage.dat", encoding="latin-1"):
    name, count = re.search(r"f_cover_\w+", line), re.search(r"' (\d+)$", line)
    if name and count:
        hits[name[0]] = hits.get(name[0], 0) + int(count[1])
print("cover points hit, last run:", hits)
sys.exit(len(hits) != 6 or 0 in hits.values())
EOF
done
