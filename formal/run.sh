#!/bin/bash
# Runs every formal proof and cover task (needs sby/yosys with the slang plugin: `. scripts/env.sh`).
set -e
cd "$(dirname "$0")"
./check_leaves.sh
sby -f -d work/timing timing.sby prove
sby -f -d work/timing_cover timing.sby cover
sby -f -d work/fetch fetch.sby prove
sby -f -d work/fetch_cover fetch.sby cover
sby -f -d work/fifo fifo.sby prove
sby -f -d work/fifo_cover fifo.sby cover
sby -f -d work/reset reset.sby prove
sby -f -d work/ni ni.sby prove
python3 gen_engine_abs.py --check
for t in ptr k0 k1 cover; do sby -f -d work/chip_ni_$t chip_ni.sby $t; done
for t in k0 k1 cover; do sby -f -d work/chip_join_$t chip_join.sby $t; done
bash join_sim/run.sh
sby -f -d work/ring_bound ring_bound.sby prove
sby -f -d work/ring_bound_cover ring_bound.sby cover
sby -f -d work/wr_spacing wr_spacing.sby prove
sby -f -d work/wr_spacing_cover wr_spacing.sby cover
for t in ring_set host_e; do
  sby -f -d work/$t $t.sby prove
  sby -f -d work/${t}_cover $t.sby cover
done
bash dmem_eq/run.sh
python3 dmem_eq/run_obs.py   # 42 proofs, about 8 min on 6 cores
