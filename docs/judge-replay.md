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
| Environment | `lyrebird` imports, Python version | printed version and path |
| Generated files | `python -m lyrebird.gen_hw --check` finds no drift between `sw/lyrebird` and `rtl/isa_pkg.sv`, `docs/isa.md`, the debug map | exit status |
| Model demo | Assembles `uart_tx_line.pasm`, runs it on the two-engine chip model over the simulated SPI host pins, decodes the TX pin with the reference UART decoder, writes a VCD | decoded bytes and `demo.vcd` |
| Model tests | Assembler round trip, CRC, coder, divider and engine tests | pytest summary |
| Formal (quick) | `check_leaves.sh` plus the unbounded any-program timing proof on the real engine RTL | sby PASS |
| Formal (full) | Every proof and cover task: timing, FIFO, reset, non-interference | six sby PASS lines |
| Lockstep (quick) | Builds both Verilator processes (FIFO depth 2 and 4) and runs one directed engine test | pytest PASS |
| Lockstep (full) | `HYPOTHESIS_PROFILE=ci` over `test/lockstep` (random, long-run, host, coder, CRC, DMEM) | pytest summary and the lockstep coverage line |

## What it does not prove

- **No GDS is rebuilt.** The GDS, precheck and gate-level test are CI artifacts of run
  [51013766937](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51013766937) (tag `v3-closes`).
- **No gate-level run.** The firmware replay on the netlist runs in CI; see
  [`gate-level.md`](verification/gate-level.md).
- **No board.** There is no FPGA bench result in this repository.

All known gaps are listed in section 9 of the [write-up](writeup/lyrebird.md).

## CI evidence

| What | Run |
|---|---|
| Layout, precheck, gate-level test (`v3-closes`) | [51013766937](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51013766937) |
| Full Python suite | [51055101990](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51055101990) |
| Lint, synthesis, area budget and lockstep | [51034039534](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51034039534) |
| Formal proofs and 34 planted bugs | [51060971422](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51060971422) |
