# RTL shadow mode for firmware tests (design note, draft)

Goal: a pytest flag `--rtl-shadow` that makes every firmware test also run the Verilator RTL chip on the same stimulus and fail on the first RTL/model difference. The firmware tests already check the model against independent oracles (decoders, CRC division, peer models). Shadow mode would add the statement "RTL equals model" on every real program, instead of only on the four scenarios of `test/lockstep/test_fw_lockstep.py`.

Base: branch `engine-coder` (the tree as of this note; `test_fw_lockstep.py`, `test_line_chip.py` and `harness.py` exist there and not yet on main).

## How the firmware tests build the Chip

- All firmware tests go through `sw/tests/fw_helpers.py` (`Bench`, `build`, `SpiHost`). The bench creates `lyrebird.chip.Chip` through the module-level name `fw_helpers.Chip` and drives only chip pins: programs and config are loaded over the SPI host (`lyrebird.host.SpiHost`), data goes through the DMEM rings, and Python peer models read the outputs and drive `ui_in[4:0]` and `uio_in` every clk.
- `sw/tests/conftest.py` already has per-test plumbing: `--div-min`, `--shard I/N` (weights in `shard_weights.json`, keyed by mode then node id), `--report-json`. A new flag fits here.
- `test_fw_lockstep.py` already shows the mechanism: monkeypatch `fw_helpers.Chip` with `RecChip`, which records `(ui_in, uio_in)` and the flat snapshot (`gen_hw.flatten_snapshot` plus `out_uo`, `out_uio`, `out_uio_oe`) of every clk. After the scenario, `test_line_chip.replay(chip, seed)` sends `R <seed>`, zeroes IMEM, then feeds the recorded pins with `P`/`S` in chunks of 64 clks and compares every implemented debug key after every clk.

## Design

1. Autouse fixture in `sw/tests/conftest.py`, active only with `--rtl-shadow` and only for the firmware modules (`test_fw_*`, `test_usb_*`, `test_eth_*`, same regex as `_FW_TESTS`). It patches `fw_helpers.Chip` (and `lyrebird.chip.Chip` for tests that construct it directly) with `RecChip`, then at teardown calls `replay()` for every recorded chip (a test may build several).
2. Stimulus equivalence: the pin stream is the only input. Host ops are already pin activity (SPI), so no separate host channel is needed. Preload of IMEM through the back door is not used (the program arrives over SPI), which also checks the host path.
3. Comparison: all implemented dbg keys every clk (as `replay` does today). This is the strong form: it catches a one-clk skew and internal-state differences that never reach a pin. A pins-only mode (`out_uo`, `out_uio`, `out_uio_oe` plus host reads) is a cheap fallback if the full compare is too slow; it would miss state that stays internal during a short test.
4. Failure report: first mismatch with the `LockstepMismatch` table (clk, key, RTL, model, last 8 clks) plus the host ops of the last 40 clks, already produced by `replay`.
5. Seeds: `R <seed>` randomises every flop and SRAM word; derive the seed from the test node id so a failure reproduces.

## Runtime and CI sharding

- Firmware tests recorded in `shard_weights.json` (mode `standard`): about 600 tests, about 2,800 s of model time in total, the single slowest 930 s. Replay cost per clk is not measured here. It must be measured on one USB test and one UART test before sizing CI (the model is Python, the RTL is Verilator, so the RTL is expected to be the cheaper side per clk, but pipe round trips at 64 clks per chunk and the per-clk dump parse are not free).
- Shard with the existing `--shard I/N`: shadow adds time roughly proportional to the clk count of each test, so add a second weight column (`shadow_seconds`) measured in the first CI run and balance on `seconds + shadow_seconds`. Each shard needs its own `vproc` build (`make -C test/lockstep`), cached by RTL hash; one vproc process per test, as `replay` already does.
- Memory: one vproc per worker; keep pytest `-j` at or below 2 locally (shared 7 GB WSL).
- Start with a nightly job on all shards; promote to a PR gate only for the subset that stays under a time budget.

## Tests that cannot shadow, and why

- Tests that do not run firmware on a Chip: `test_asm*`, `test_area_budget`, `test_challenge_tools`, `test_divider`, `test_crc`, `test_coder`, `test_engine*`, `test_dmem_*`, `test_prop_*` (model-unit and property tests; the module-level lockstep tests in `test/lockstep` already cover the RTL for these).
- Tests that poke the model behind the pins: direct `Chip.host_reg_write`, `Chip.ctrl`, direct FIFO push/pop on `engines[e]`, or snapshot edits. The RTL cannot see those writes. They either need the debug write ports of `vproc` (`C`, `X`, `E`, `T`, `U` commands, as `harness.run_lockstep` uses) or are excluded. A recorder wrapper can log such calls and replay them through those ports for the registers the RTL implements (`RTL_REGS`).
- Chips with N other than 2: `replay` hard-codes `shared_proc(2)`; N=3 tests need an N=3 vproc build and a parameter on `replay`.
- Scaled-clock chips (`f_clk` below 60 MHz): the pin stream is still valid, but firmware that runs a divider of 1 relies on the model-side behaviour; confirm the RTL divider matches (it does for period 256) before including them. `--div-min` runs shadow like the standard ones.
- Keys without RTL (`unimplemented_keys.txt`): skipped and counted, not compared. As engine-coder lands more keys, the shadow compare strengthens automatically; the coverage ratchet in `harness.SEEN` must not be applied per test (too few values per key), only over the whole session.
- Anything gated on engine-coder merging: the CRC bank, line coder and DMEM chain keys.

## Open points for review

- Measure replay clks per second and the real total clk count of the firmware suite.
- Decide full-key compare vs pins-only for the PR gate.
- Whether a test that builds two chips needs two vprocs (yes) and whether `shared_proc(2)` can be reused sequentially (it resets on `R`).
