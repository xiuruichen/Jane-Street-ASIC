# Judge replay

To try a protocol of your own instead, see [`examples/new-protocol/`](../examples/new-protocol/README.md).

One command runs the parts of the submission that can be checked from a fresh
clone without hardening the chip:

```sh
pip install -e "sw[dev]"
./scripts/judge_replay.sh          # quick, one to two minutes
./scripts/judge_replay.sh full     # adds the full model, formal and lockstep suites: 90 to 100 minutes on 4 cores
```

`scripts/env.sh` is sourced when present, so the WSL tool setup (oss-cad-suite,
PDK paths) is picked up automatically. Missing `verilator` or `sby` produces a
labelled SKIP, not a failure; the Python model still runs.

The workflow `judge-replay` runs both modes on a clean GitHub machine with only the
setup named on this page. Run [52020361157](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/52020361157), commit `c26ebfd`, 2026-12-26:

| Mode | Steps | Time |
|---|---|---|
| `quick` | **7 passed, 0 failed, 1 skipped** | 33 seconds |
| `full` | **8 passed, 0 failed, 1 skipped** | 102 minutes: model 29 (2,295 passed, 203 skipped), formal 19, lockstep 54 (538 passed, 4 skipped, 1 expected failure) |

The skipped step is the labelled GDS/GL step. The long suites use four processes; `JOBS=N` changes that.

**Expected skips inside the full model suite: 203 tests.** They compare the firmware with
outside programs (`sigrok-cli`, `multimon-ng`, `rtl_433`, `tshark`) and skip when the program is
not installed. The CI workflow `sw` installs these programs and treats a missing one as an error.

## What the replay proves

| Step | What it checks | Evidence produced |
|---|---|---|
| Environment | `lyrebird` imports, Python version | printed version and path |
| Generated files | `python -m lyrebird.gen_hw --check` finds no drift between `sw/lyrebird` and `rtl/isa_pkg.sv`, `docs/isa.md`, the debug map | exit status |
| Model demo | Assembles `uart_tx_line.pasm`, runs it on the two-engine chip model over the simulated SPI host pins, decodes the TX pin with the reference UART decoder, writes a VCD | decoded bytes and `demo.vcd` |
| Model tests | Assembler round trip, CRC, coder, divider and engine tests | pytest summary |
| Model tests (full) | The whole Python suite at divider 2 and above | pytest summary |
| Formal (quick) | `check_leaves.sh` plus the unbounded any-program timing proof on the real engine RTL | sby PASS |
| Formal (full) | Every proof and cover task: timing, FIFO, reset, non-interference | six sby PASS lines |
| Lockstep (quick) | Builds the Verilator process (FIFO depth 2, as in the chip) and runs one directed engine test | pytest PASS |
| Lockstep (full) | Builds a second process with FIFO depth 4, then `HYPOTHESIS_PROFILE=ci` over `test/lockstep` (random, long-run, host, coder, CRC, DMEM) | pytest summary and the lockstep coverage line |

## What it does not prove

- **No GDS is rebuilt.** The GDS, precheck and gate-level test are CI artifacts of run
  [51655282802](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51655282802) (tag `v6-closes`).
- **No gate-level run.** The firmware replay on the netlist runs in CI; see
  [`gate-level.md`](verification/gate-level.md).
- **No board.** The FPGA results are in [`fpga-replay.md`](verification/fpga-replay.md).

All known gaps are listed in section 8 of the [write-up](writeup/lyrebird.md).

## CI evidence

| What | Run |
|---|---|
| Layout, precheck, gate-level test (`v6-closes`) | [51655282802](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51655282802) |
| This replay, both modes, on a clean machine | [52020361157](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/52020361157) |
| Full Python suite | [51749356625](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51749356625) |
| Lint, synthesis, area budget and lockstep | [51894636271](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51894636271) |
| Formal proofs and 46 planted bugs | [51712513766](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51712513766) |
| Isolation proof on the whole chip | [51712513886](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51712513886) |

## Check each claim yourself

Commands run from the repository root. Run `pip install -e "sw[dev]"` first. The full Python suite is long: allow 30 minutes or more on one core, or add `-n auto`. Tools for the RTL steps (Verilator, SymbiYosys, Yosys) come from `. scripts/env.sh`. CI run numbers are public: `gh run view <id>` or `https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/<id>`.

| Claim | Command | Expect |
|---|---|---|
| The model, demo, formal timing proof and lockstep build work from a clean checkout | `./scripts/judge_replay.sh` (add `full` for the whole suites) | PASS lines; the GDS step is a labelled SKIP |
| 2,504 model tests pass, 0 fail, 0 skip, 0 expected failures (91 divider-1 tests deselected, each with a twin or a documented limit) | `cd sw && python -m pytest -q --div-min=2`; in CI: `gh run view 51749356625 --log` and search for `mode=standard`. Without the outside programs named above, 203 of these tests skip | `collected=2504 ran=2504 passed=2504 failed=0 skipped=0 xfailed=0 deselected=91` |
| Program count: 120 counted, 127 files | `ls sw/firmware/*.pasm`; the single counting rule, the seven excluded files and the "Breadth split" table are in `docs/protocols.md`; `cd sw && python -m pytest -q tests/test_fw_catalog.py` | 127 files, 7 excluded (`uart_tx`, `uart_rx`, `ws2811_tx`, `spdif_line`, `spi_sink`, `ac97_capture`, `aud_feed`); catalog test passes |
| Every program meets divider 2 (the minimum of the pipelined fetch) | `cd sw && python -m pytest -q --div-min=2 tests/test_fw_div2.py`; CI run 51749356625 (standard mode runs at `--div-min=2`) | `KNOWN_FAIL` is empty; 0 failed |
| Centred RESYNC: 10BASE-T receive passes a fast transmitter; the old rule fails it | `cd sw && python -m pytest -q tests/test_fw_ethernet_rx.py -k "real_rate or old_resync"` | pass, including `test_old_resync_rule_would_lose_the_fast_frame` |
| RESYNC bands before and after | table "RESYNC rule change, measured bands" in `docs/protocols.md`; rule text in `docs/isa.md` ("RESYNC centring ruling") | old and new band per program |
| 10BASE-T receive locks after a shortened preamble, and on a swapped pair with the invert option | `cd sw && python -m pytest -q tests/test_fw_ethernet_rx.py -k "preamble or reversed"` | all pass (these were expected failures until the Manchester receiver learned to correct its own bit alignment, 6b92c0a) |
| 10BASE-T transmit decodes in scapy and tshark | `cd sw && python -m pytest -q tests/test_fw_ethernet.py`; open `docs/ethernet/lyrebird-udp.pcap` in Wireshark | pass; FCS and UDP checksums verified |
| Engine proofs hold for any program | `. scripts/env.sh && bash formal/run.sh` | all sby tasks pass |
| The proofs catch planted bugs (46 of 46) | `python3 formal/mutate.py`; in CI `gh run view 51712513766 --log` and search for `KILLED` | 46 different bugs `KILLED`, none `SURVIVED` |
| The final netlist equals the RTL (9,037 of 9,037 obligations, two solvers), and 11 planted netlist faults are caught | `gh run view 51752125025 --log` and search for `PROVED` and `controls:`; to rerun, see `formal/lec/README.md` (about two minutes for the first solver) | `PROVED, 9037 of 9037`; `controls: 14 of 14 as expected` (11 faults, and 3 broken netlists refused) |
| Random traffic on the whole chip: no difference from the model, no lost word, no leak between engines in 4,000 pairs | `test/chip_random/run_all.sh quick`; in CI `gh run view 51749510123 --log` and search for `reports,` | `0 failures` for random, directed and isolation; 20 of 22 faults `caught` |
| The time between pin events lies inside bounds computed from the program | `python scripts/timing/pintiming.py sw/firmware/uart_tx.pasm` for one program; in CI `gh run view 51894359053` | 1,228,809 recorded gaps, 0 outside; table in `docs/verification/pin-timing.md` |
| 22 hand-planted engine mutants are killed by lockstep | `python3 scripts/mutate.py`; in CI `gh run view 51565157969 --log` and search for `/22]` (four parallel jobs) | 22 of 22 killed |
| Generated mutants on the frozen RTL: 3,229 of 3,474 killed, 245 equivalent, 0 unclassified | `gh run view 51169400944 --log` and search for `Raw kill rate`; then the bench checks in `test/lockstep/coder/spec.py`. To rerun: `python3 scripts/mutgen/mutgen.py plan --out plan.json`, then `run --plan plan.json --shard 0 --shards 40 --out res_0.jsonl` per shard | the run shows 3,193 of 3,474 and failed its gate on 36 survivors that were not equivalent; the added checks kill all 36 (`gh run view 51287898191 --log`: the three modules concerned, 1,520 of 1,594 killed, gate green). Table and history in `docs/verification/mutations.md` |
| Nightly mutation gate status on main | `gh run list --workflow mutation --branch main --limit 5` | read the newest run; 51565157969 (Dec 24, on b1e3d76) passed. A nightly run covers fewer modules, so its counts are lower than those of the full campaign |
| N=3 test harden numbers (H7) | `docs/research/spike-results.md`, section "FP4 harden 7" | slow -1.734 ns, DRT 0, LVS clean |
| `v6-closes`: the complete chip closes 60 MHz | `git show v6-closes` (annotated tag on f8f9cbb); `gh run view 51655282802 --json conclusion,headSha`; `gh release download v6-closes -p tt_submission.zip` (the GDS); also `precheck_reports.zip`, `gatelevel_test_results.zip`, `GDS_logs.zip`. In `GDS_logs`, read the timing reports per corner in `runs/wokwi/60-openroad-stapostpnr`, and area and utilisation in `runs/wokwi/final/metrics.json` | gds, precheck, gl_test green; setup slow +1.574, typ +6.930, fast +10.041 ns, TNS 0; hold +0.817 / +0.500 / +0.234; DRT 0, LVS clean, antenna 0; `design__instance__area` 1,151,250 with 178,697 macros and 368,037 fill; `design__instance__utilization__stdcell` 0.587 |
| Why the pipelined fetch was needed | `gh run view 49543666042 --json conclusion,headBranch,headSha`; same for 49557142055 and 49610252207; read the STA reports in each run's `GDS_logs` artifact | branch `v0-real`, all red; setup -3.137, -3.007, -3.79 ns |
| CI state of main | `gh run list --branch main --limit 10` | read the conclusions; nothing here is claimed green unless it is |
| Gate-level boot and pin replay on the `v6-closes` netlist (63,366 pin cycles) | `gh release download v6-closes -p gatelevel_test_results.zip`, then read `results.xml`: `spi_boot_pin_replay` passes, `sim_time_ns` 1,014,104 at a 16 ns clock (`test/test.py`: 15.5 clocks for the reset, then one compare per clock); the replay is zero-delay (`test/Makefile` has no SDF) | pass; (1,014,104 / 16) - 15.5 = 63,366 clocks |
| All 127 program files run on the `v6-closes` netlist | `gh run view 51749356591`; method and per-program table in `docs/verification/gate-level.md` | 1,476 chip runs from 1,338 tests, 672 million clocks, every output pin equal to the model |
| Three programs run on the netlist with extracted delays, three corners, 60 MHz | `gh run view 51689586257`; method in `test/sdf/README.md`; repeat with `gh workflow run sdf` | 9 clean runs, 392,196 clocks, 0 mismatches, 0 timing violations; 7 planted faults caught |
| GDS and logs are kept outside CI retention | GitHub Releases `v6-closes` (the build to submit) and `v0-safe` (the first complete chip) | assets: `tt_submission`, `precheck_reports`, `GDS_logs`, `gatelevel_test_results` |
