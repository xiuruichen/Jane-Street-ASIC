#!/usr/bin/env bash
# Simulate the replay harness with the chip's RTL, and the flash reader with the golden model. VECTORS: the folder
# "recorded" of fpga-replay.tar.xz (release v6-closes).
set -eo pipefail
cd "$(dirname "$0")/../.."
OUT=fpga/replay/out/sim; mkdir -p "$OUT"
PYTHON=${PYTHON:-python3}
"$PYTHON" fpga/replay/test_flash_read.py &
SRC="src/isa_pkg.sv $(ls src/*.sv | grep -v isa_pkg | tr '\n' ' ') src/tt_um_lyrebird.v fpga/sram_bram.sv fpga/replay/replay_core.sv"
verilator --cc --exe --build -j 4 -O3 --x-assign unique --x-initial unique -Wno-fatal -Wno-lint -Wno-style \
  --top-module replay_core -GCLKS_PER_BIT=8 -GAW=13 -CFLAGS "-O2 -DCLKS_PER_BIT=8" --Mdir "$OUT" \
  $SRC "$PWD/fpga/replay/sim_top.cpp" > "$OUT/build.log"
cd "$VECTORS"                                   # three runs too short for a clock pause with this small FIFO, two longer than it
"$PYTHON" "$OLDPWD/fpga/replay/test_replay.py" "$OLDPWD/$OUT/Vreplay_core" 8192 \
  vectors-3/7afe513453c55014-52fcfd80-47488.rp vectors-6/18e7283f6183bf86-0a1a3b97-72644.rp \
  vectors-3/36155b6566b175d9-9b4e1018-17154.rp vectors-4/50aabd700add952f-a166eeab-20688.rp \
  vectors-1/88f3f957f0716e2b-dc37ff17-41530.rp
wait $!
