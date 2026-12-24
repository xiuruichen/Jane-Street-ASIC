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
  grep -a cover_ work/coverage.dat | grep -ao "f_cover_[a-z_]*\|' [0-9]*$" | paste - - | sort -u
done
