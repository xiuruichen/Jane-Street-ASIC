# Judge replay

One command runs the parts of the submission that can be checked from a fresh
clone without hardening the chip:

```sh
pip install -e "sw[dev]"
./scripts/judge_replay.sh          # quick, about 5-10 minutes
./scripts/judge_replay.sh full     # adds the full model and lockstep suites
```

`scripts/env.sh` is sourced when present, so the WSL tool setup (oss-cad-suite,
PDK paths) is picked up automatically. Missing `verilator` or `sby` produces a
labelled SKIP, not a failure; the Python model still runs.

Tested from a fresh worktree at `23b71a0` on 2026-12-12: **7 passed, 0 failed,
1 skipped** (the skip is the labelled GDS/GL step). The UART demo decoded
`Hello, Lyrebird!`, the model slice ran 91 tests in 5.97 s, the formal timing
proof passed, and the lockstep build plus directed test passed.

## What the replay proves

| Step | What it checks | Evidence produced |
|---|---|---|
| Environment | `polyglot` imports, Python version | printed version and path |
| Generated files | `python -m polyglot.gen_hw --check` finds no drift between `sw/polyglot` and `rtl/isa_pkg.sv`, `docs/isa.md`, the debug map | exit status |
| Model demo | Assembles `uart_tx_line.pasm`, runs it on the two-engine chip model over the simulated SPI host pins, decodes the TX pin with the reference UART decoder, writes a VCD | decoded bytes and `demo.vcd` |
| Model tests | Assembler round trip, CRC, coder, divider and engine tests | pytest summary |
| Formal (quick) | `check_leaves.sh` plus the unbounded any-program timing proof on the real engine RTL | sby PASS |
| Formal (full) | Every proof and cover task: timing, FIFO, reset, non-interference | six sby PASS lines |
| Lockstep (quick) | Builds both Verilator processes (FIFO depth 2 and 4) and runs one directed engine test | pytest PASS |
| Lockstep (full) | `HYPOTHESIS_PROFILE=ci` over `test/lockstep` (random, long-run, host, coder, CRC, DMEM) | pytest summary and the lockstep coverage line |

## What it does not prove

- **No GDS is rebuilt.** The committed `src/` is the Tiny Tapeout spike stub
  until the `v0-safe` gate. The real GDS, precheck and gate-level runs are CI
  artifacts, not local outputs.
- **No gate-level firmware run.** The engine gate-level suite does not exist
  yet; `gl_test` in CI is green on the stub only.
- **No board.** There is no FPGA bench result in this repository.

Those gaps are stated in `README.md` and tracked as G1/G2/G7 in
`docs/research/competitive-audit.md`.

## CI evidence (do not take the local replay as the whole story)

At the time of writing (`0eb72f1`):

- GDS, precheck and stub gate-level: run
  [48919379403](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/48919379403)
  (green, 12m18s).
- Full `hw` workflow (lint, synthesis, area budget, STA floor, lockstep):
  run [48915415262](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/48915415262)
  (green, 24m39s).
- `formal` at `171c88f`:
  run [48920270303](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/48920270303)
  (green, 2m2s).
- `r4verify` after the mutation retarget:
  run [48919814741](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/48919814741)
  (manual dispatch; the all-mutant job is long).

When the real-engine GDS lands, this page gets the new run ID and the replay
gains a gate-level waveform step. Until then the replay is honest about what it
skips.
