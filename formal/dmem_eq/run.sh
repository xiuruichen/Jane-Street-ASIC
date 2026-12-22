#!/bin/bash
# Equivalence of four dmem_rings mutants to the original, under the ring-size contract: per engine,
# base + size <= 512 for TX and RX on every clk (proven as the ring bound in ring_bound.sby, premise in wr_spacing.sby).
# Each mutant (<id>.sv, module renamed dmem_rings_m, generated from plan7 by scripts/mutgen) is mitered against
# ../../rtl/dmem_rings.sv with abc pdr (unbounded). Needs `. scripts/env.sh` (sby, yosys with slang).
set -e
cd "$(dirname "$0")"
RTL=$(realpath ../../rtl)
for id in 1886eabbbd a4b2f4cb9b 4ba5121fb9 4031c368bd; do
  d=work/dmem_eq_$id
  rm -rf "$d"; mkdir -p "$d"
  sed "s/^module dmem_rings /module dmem_rings_m /" "$id.sv" > "$d/dmem_rings_m.sv"; cp f_eq_dmem.sv "$d/"
  cat > "$d/eq.sby" <<SBY
[options]
mode prove

[engines]
abc pdr

[script]
plugin -i slang
read_slang --top f_eq_dmem isa_pkg.sv dmem_rings.sv dmem_rings_m.sv f_eq_dmem.sv

memory_map
setundef -zero -init
techmap
setundef -zero

[files]
$RTL/isa_pkg.sv
$RTL/dmem_rings.sv
dmem_rings_m.sv
f_eq_dmem.sv
SBY
  (cd "$d" && sby -f -d run eq.sby)
done
