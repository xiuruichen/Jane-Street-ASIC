#!/usr/bin/env bash
# Simulate the chip behind the USB bridge and run the board's self-test on it. OUT: build directory.
set -eo pipefail
cd "$(dirname "$0")/../.."
OUT=${OUT:-fpga/out/sim}; mkdir -p "$OUT"
SRC="src/isa_pkg.sv $(ls src/*.sv | grep -v isa_pkg | tr '\n' ' ') src/tt_um_lyrebird.v fpga/sram_bram.sv fpga/uart_spi_bridge.sv fpga/cmod_core.sv"
verilator --cc --exe --build -j 2 -O3 --x-assign unique --x-initial unique -Wno-fatal -Wno-lint -Wno-style \
  --top-module cmod_core -GCLKS_PER_BIT=60 -CFLAGS "-O2 -DCLKS_PER_BIT=60" --Mdir "$OUT" $SRC "$PWD/fpga/sim/uart_pipe.cpp" > "$OUT/build.log"
"${PYTHON:-python3}" fpga/sim/test_bridge.py "$OUT/Vcmod_core"
