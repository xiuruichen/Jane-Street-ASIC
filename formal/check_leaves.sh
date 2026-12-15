#!/bin/bash
# The congruence lemmas in f_state_eq.svh (F_CONGR) are only valid for combinational modules. Fail if any of the
# leaf modules they name contains a clocked or latched process or a memory.
cd "$(dirname "$0")/../rtl"
if grep -nE "always_ff|always_latch|always *@|posedge|negedge|\bmem\b" shifter.sv rot16.sv pin_spread.sv ks_adder.sv crc_core.sv; then
  echo "leaf module is not purely combinational: F_CONGR is unsound"; exit 1
fi
echo "leaf modules combinational: ok"
