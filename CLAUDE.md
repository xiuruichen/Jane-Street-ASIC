# CLAUDE.md: Polyglot handoff context

This file is the handoff between sessions and computers. Read it first, and keep the **Current state** section updated and pushed at the end of every work session.

## What this is
Polyglot is our entry to the Jane Street protocol-emulator ASIC competition: IHP 130nm CMOS5L via Tiny Tapeout, 8x4 tiles. **The deadline is Jan 18 2027, 11:59pm AoE**, and we aim to submit by Jan 17.
- Approved design: `docs/superpowers/specs/2026-12-09-polyglot-design.md`
- Competition rules and research: `docs/research/competition-notes.md`

## Working agreement
- **The user is the PM. Claude is the principal engineer.** The user knows Python and has no HDL, FPGA or ASIC flow experience. Claude makes the technical calls and states them plainly. Ask the user only about scope, money, priorities, accounts and admin-only actions.
- The user wants a **moonshot**: aim to be one of the roughly 4 designs taped out.
- The user works from more than one computer. **Commit and push everything**: plans, decisions and status. Nothing important should live only in local files.
- **No Claude attribution in commits, pushes or PRs.** That means no Co-Authored-By trailers and no "Generated with Claude Code" lines.
- The repo is **public**, at https://github.com/xiuruichen/Jane-Street-ASIC. Never commit secrets.

## Decisions already made (don't reopen)
- **Architecture:** "PIO++" bit-engines. Each has a line coder, a CRC unit that takes any polynomial, an edge-resync fractional divider, wait-with-timeout and an ALU with jump tables. They share SRAM and are loaded over an SPI host interface.
- **HDL: SystemVerilog** (PM reopened this on Dec 10; supersedes the earlier Hardcaml choice). Hardcaml was spiked: the stub hardened and passed precheck and gl_test, and it stays in git history. SV was chosen for execution reliability on a 5-week schedule, native module hierarchy for per-module area and congestion attribution (routing is the binding constraint), and because the floorplan work is already Verilog. The Jane Street post states no HDL preference. Python stays for the assembler, golden model, host driver and test harness.
- **Verification architecture:** Verilator persistent process + Hypothesis lockstep against the Python `Chip` with shrinking; cocotb for gate level and sigrok/scapy oracles; immediate assertions shared by simulation and SymbiYosys; Verilator coverage.
- **Engines:** N=2 is the baseline. N=3 is a stretch, taken only if a lean engine fits the area budget and an N=3 harden closes detailed routing (DRT 0). N_ENGINES stays a parameter. Demos and firmware must work on 2 engines.
- **Clock:** signoff target 60 MHz (16.67 ns). Fallback if the slow corner fails: pipeline `A_DOUT` plus minimum divider 2, decided on data.
- **Hardware (revised Dec 10):** an FPGA bench is approved (Digilent Cmod A7-35T + SparkFun 24 MHz analyzer + USB plug; PM ordering). Bring-up starts after `v0-safe` and is cut first if the chip schedule slips. Pins are not 5 V tolerant: never wire USB VBUS to the board.
- **Cut order if behind:**
  1. Ethernet RX and dual-edge sampling
  2. (extra engines: already taken, the baseline is N=2)
  3. full-speed USB, falling back to low speed
  4. CAN, JTAG and SWD breadth

  Never cut the golden model with co-sim, the formal core, the gate-level suite, the post-freeze protocols, the write-up, or a clean GDS.
- **The RTL was frozen on Dec 29 (tag `rtl-freeze`; planned for Jan 12).** Protocols added after the freeze prove flexibility.
- **Chip top and Dec 19 layout (PM, Dec 15):** Claude owns the chip top and the `v0-safe` layout, taken over from Codex. PR #5's pin-boot work is integrated through branch `v0-real`; PR #5 itself is not merged as is.
- **Competitive audit is private (PM, Dec 15):** `docs/research/competitive-audit.md` is removed from the repo and ignored by git. The log is kept outside git. Public docs say only that it is kept privately.
- **Docs-only pushes skip the chip workflows (PM, Dec 15):** `paths-ignore` on gds, hw, sw, coder, host, formal, test, fpga and r4verify. `docs/isa.md` (read by `gen_hw --check` and `test_gen_hw`) and `docs/info.md` (Tiny Tapeout) still trigger them. docs and site keep running. Put `[skip ci]` in docs-only commits anyway.
- **Pipelined fetch (decided Dec 15 on data):** a registered instruction word, at least 2 clks per tick, 30 M instructions/s per engine at 60 MHz. This is the fallback named above. It is in progress on branches, not on `main`.

## Environment notes
- Builds must run in **WSL2 Ubuntu 24.04**, inside the WSL filesystem (`~/...`), never in OneDrive or `/mnt/c`.
- Tools: Docker, oss-cad-suite (yosys, Verilator, SymbiYosys, iverilog), Python with Hypothesis and cocotb, sigrok-cli, scapy, tt-support-tools and LibreLane (CI uses 3.1.0rc1) with the `ihp-sg13cmos5l` PDK. opam/OCaml/hardcaml stay installed from the spike but are no longer needed.
- Line endings are LF, enforced by `.gitattributes`.

## Current state
Updated 2027-01-01 (main). Plan: `docs/superpowers/plans/2026-12-10-phase2-rtl.md`. The README status table and section 8 of the write-up are the public source of truth; keep them in sync.
- **The build to submit is `v6-closes` (Dec 24):** layout of f8f9cbb, gds run 51655282802, LibreLane 3.1.0 (Tiny Tapeout requires >= 3.1.0). Setup slow +1.574 ns, hold +0.234 ns, routing, LVS and antenna clean, precheck and gate-level test pass. Netlist SHA-256 `a74e8d46...`, GDS content hash `93576d42...` (`scripts/gds_same.py`), identical in run 51632613488. All 127 program files replay on it without a difference: 1,476 runs, 672,805,359 clocks (`gl-firmware` run 51749356591). Voltage drop 14.9 / 66.4 mV (run 51680793863). The GitHub release holds all artifacts. README, write-up, supporting pages and workflow defaults use this build. The film is an asset of release `v6-closes`; workflow `film` renders it (run 51966473627), and `site.yaml` copies it to the website.
- **Submission tags (Dec 29):** `submission-rc1` (35287f6) had every workflow started on it. Its layout (gds run 52431464102) has the same netlist SHA-256 and GDS content hash as `v6-closes`. `submission-1` is the tag for the form; it differs from rc1 only in documents. The form needs a passing gds run on the submitted tag: check with `gh run list -w gds -b submission-1`. If documents change after it, make a new tag and run gds on that tag. Then fill `TAG` and `RUN` in the form text only. `submission-1` is the fallback: its gds run 52463931064 passed (gds, precheck, gl_test), with the netlist SHA-256 and GDS content hash of `v6-closes`. Main has newer documents (WS2812 example in the write-up, protocol answer, seal by GDS content), so the last tag is still to come, by Jan 15. Before it, bring the README timeline up to date and add the outsider results; the write-up no longer promises them.
- **The final netlist ran on a real FPGA (Jan 1):** SQRL Acorn CLE-215+ of fpgas.online (PM approved using the shared boards), 40 MHz. All 1,476 accepted chip runs (672,805,359 clocks) equal the model, and the chip read 4,332,344 bytes from the board's SPI flash without an error. Results `docs/verification/fpga-replay.md`, code `fpga/replay`, workflow `fpga-replay`, bitstreams and board output in release `v6-closes`. The board is restored and released. Rules for another session there: claim a free board, temporary load only, never write the flash, put the stock image back, never commit the site's ssh password.
- **Current submission candidate: tag `submission-2`** (5305f75, with the FPGA results). Its gds run 53115018564 passed (gds, precheck, gl_test), with the netlist SHA-256 and GDS content hash of `v6-closes`. Form text with this tag and run filled in: `C:\Users\chenf\form-submission-2.md` (local). `submission-1` is the older fallback with its own text `C:\Users\chenf\form-submission-1-FALLBACK.md`. A last tag is needed only if documents change, for example with outsider results.
- **Blind round done:** 15 of 16 passed on the first try; the 16th failed through a fault in its test (`docs/process/blind-round/results.md`; workflow `blind-round` repeats it).
- **The mismatch found by the random chip test is explained; the RTL is right.** The test (`test/chip_random/`) wrote 4 to the `FIFO` register. The depth is a build parameter, 2 in the submitted chip, while the model follows the register. With the depth kept at 2, 40 of 40 random runs match (10.0 million clocks). `docs/host.md` now says so.
- **Firmware branches are merged to main (Dec 24).** Not merged on purpose: hub75_row, sbus_tx, knx_tp1_tx.
- **The final netlist is proven equal to the RTL (Dec 25, merged):** `formal/lec`, workflow `lec`, run 51752125025: 9,037 of 9,037 obligations with ABC and with Yices, 14 of 14 controls. A new layout needs a new `GDS_RUN`, `RTL_COMMIT`, `NETLIST_SHA256` in `lec.yaml` and maybe a new `state_map.json`.
- **Totals in the documents (Dec 25):** sw 2,504 tests (run 51749356625); gate replay 1,338 tests, 1,476 runs, 672,805,359 clocks, 0 differ (run 51749356591). Change both together if programs are added.
- **Random chip test and isolation campaign merged (Dec 25):** `test/chip_random`, workflow `chip-random` (start by hand), run 51749510123: 0 failures, 20 of 22 planted faults caught.
- **`judge_replay.sh full` was broken until Dec 26 (fixed):** it did not build the simulator with FIFO depth 4 that some lockstep tests need, and it never ran the full model suite. The chip was not at fault. The workflow `judge-replay` now runs both modes on a clean machine.
- **Pin timing merged (Dec 26):** `scripts/timing`, `docs/verification/pin-timing.md`, workflow `timing` (start by hand on main), evidence run 51894359053.
- **Invented round done and merged (Dec 27):** 32 protocols made up by AI sessions, drawn from 50. First score 23 of 32 (it stays). All nine fails came from one bench fault: model and replay had different random contents in unwritten data memory. With equal contents all 32 pass unchanged on RTL and netlist (`docs/process/invented-round/results.md`, workflow `invented-round`, run 52055563843). Always give both numbers. Never push the encrypted archive (`C:\Users\chenf\inv-lock`): it holds session transcripts.
- **Judge replay is green on a clean machine:** run 52020361157, quick 33 s, full 102 min, 8 passed, 0 failed, 1 skipped.
- **Simulation with extracted delays (`test/sdf`, workflow `sdf`, run 51689586257):** three programs, three corners, no difference and no timing violation. The two hold violations of an earlier attempt came from unannotated memory limits.
- **Whole-chip isolation proof (`formal/f_join.sv`, merged):** one proof with both real engines replaces the written join (runs 51691617926 and 51691617732). Planted-bug count is 46.
- **Earlier accepted build (`v5-closes`, now a fallback).** Layout of 194abea, CI run 51162158236, LibreLane 3.1.0rc1: slow-corner setup +1.585 ns at 16.67 ns, holds clean, DRT 0, LVS clean, antenna 0, precheck and gate-level test green. Run 51217071471 rebuilt the identical netlist (SHA-256 `ba8c7c1f37e3...`). So did run 51240999456 on main (6314f15), and its GDS is identical except for date stamps (`scripts/gds_same.py`). GitHub release `v5-closes` keeps all artifacts of the accepted run. Fallbacks: `v4-closes` (610c87b, run 51095223336) and `v3-closes` (d77ea9c, run 51013766937).
  - Known in `v6-closes`, not blocking: 112 slow-corner slew violations and 1 maximum-capacitance violation in the fast corner (`imem0` `A_DOUT[16]`, 65.3 fF against 64). See write-up section 8.
  - Timing work is over. `rsz_postcts_collapse.tcl` removes the repair tool's own buffer chains; the history is in `docs/writeup/timing-history.md`.
- **Branches:** `final` is the integration branch for the submission. Before any merge to main, compare the files with the path filter in `gds.yaml`, so that it does not start a second harden. `timing-cuts` is parked. Do not merge `mutation4`: one commit holds 249 MB of generated files.
- **Programs:** 120 counted programs in 74 families (127 `.pasm` files). An outside tool takes part in checking 97; 23 have only our own reference (list in `docs/protocols.md`).
- **Submission form:** paste-ready answers in `docs/process/submission-form.md`; `python scripts/check_form.py` checks lengths and links. `TAG` and `RUN` are filled in only in the form.
- **Verification:** formal contracts and mutation results are in `docs/verification/mutations.md`. Generated campaign on the frozen RTL: 3,229 of 3,474 mutants killed, 245 classified as equivalent (CI run 51169400944 plus 36 closed by new checks in `test/lockstep/coder/spec.py`).
- **Open risks:**
  - **Routing:** Metal3 is the only horizontal signal layer and N=3 is unproven in a full flow, so N=2. Metal1 routing breaks LVS: do not use.
  - **Area:** the engine limit is 145,200 um2 for N=2 (`scripts/area_budget.py`), set from a build that closes. The engine is at 144,919 um2, so new engine logic needs a matching cut.
  - **Formal and mutation coverage:** Re-run `bash formal/run.sh` and `python3 formal/mutate.py` after engine interface changes.
  - **IR drop:** the flow step stays off (`RUN_IRDROP_REPORT` 0, false short at the SRAM macros). Use the `ir-drop` workflow with the gds run id instead: `v6-closes` drops 14.9 mV at default activity and 66.4 mV with every signal toggling, against a limit of 120 mV (`docs/verification/voltage-drop.md`).
  - **Heavy WSL jobs go through `~/bin/heavy CMD...`** (one at a time, 3.5 GB limit). Several at once ran the VM out of memory on Dec 24.
  - **Disk and RAM:** C: has about 25 GB free, but Windows RAM often drops to about 1 GB and background jobs then get killed. Run heavy local jobs in the foreground, one at a time, and harden only in CI.
- **Rulings made during execution** (also recorded in `docs/isa.md`):
  - SET imm is 16 bits; SETR writes TMR, MATCHV, MATCHM and DIV. MATCH tests the newest 16 ISR bits. Two host-loaded CRC banks, each with its own register (one bank was rejected).
  - RESYNC acc is `(period >> 1) + 128` for period > 256, else 0.
  - The line force (CFG LINE_FORCE) is queued behind buffered data. Pin priority is line, then side, then OUT/SET. The Chip applies a 2-flop input sync.
  - Non-interference claim: engine k's timing and pins are independent of other engines and the host, except via declared shared resources.
- **Tooling:**
  - PR #5 direct FIFO chain: quick judge replay 8 pass, 1 post-route skip. Host-idle UART to SPI, all 256 bytes in both RTL runs; mapped replay 63,366 cycles including four bridged bytes. Exclusive endpoint ownership required (host collision priority differs from model). Synthesized logic 302,875 um2. No DMEM rings yet.
  - `make -f test/pin_boot/Makefile mapped` runs four-state functional replay on the Yosys/ABC IHP standard-cell netlist with vendor SRAM models. CI artifact `mapped-pin-replay` contains the mapped netlist and vectors. Pre-layout, no delay annotation. Physical signoff still requires the real TT wrapper and routed design.
  - Hot reload: after UART, restart preserves OSR state. Queue the first WS2812 pixel and inject `pull block` while halted before starting. The pin test checks 24 pulses, spacing, widths and latch across two host speeds (105,012 clocks total).
  - `make -f test/pin_boot/Makefile check` verifies direct TX/RX, interrupted and burst reads, reload and all 256 gapless UART bytes at two SPI rates (438,420 pin clocks total).
  - WSL (`~/polyglot`) is the primary clone. `gh` is at `"/c/Program Files/GitHub CLI/gh.exe"` on the Windows side.
  - Running `wsl.exe bash -lc "..."` from Git Bash mangles `$`. Write a script file and run it: `MSYS_NO_PATHCONV=1 wsl.exe -d Ubuntu-24.04 -- bash -l /mnt/c/.../script.sh`.
  - Never two hardens at once.
- **Documents:** the write-up is `docs/writeup/lyrebird.md`; decision and timing detail is in `docs/writeup/timing-history.md`; the notebook is only a dated log. Check every number against its CI run before changing it.
- **Next steps:**
  1. Mutation table published (done).
  2. The RTL is frozen. Change it only for a real bug, and then harden and replay again.
  3. Blind round (`docs/process/blind-round/`): 16 protocols drawn by drand. All 16 tests are written and their hashes and sheets are pushed (`judges.sha256`): never edit a `judge.py` in WSL `~/blind-judge` (backup in `C:\Users\chenf\blind-judge-backup`). The author is a separate session started in `C:\Users\chenf\blind-author` (it holds the kit and its own CLAUDE.md); a session that has seen the tests must never write, debug or hint at firmware. Score in WSL `~/lyrebird-pin` with `PYTHON=~/polyglot/.venv/bin/python bash scripts/challenge/blind/score.sh /mnt/c/Users/chenf/blind-author ~/blind-judge ~/blind-rtl-pin/rtlsim ~/blind-results`. Afterwards search the author's session log for forbidden reads. The assembler, model and RTL stay pinned to b03212f for the whole round. Results, failures included, go in `results.md`.
  4. More programs toward 125, each with an independent check. Prefer recordings of real devices (`docs/verification/real-captures.md`): they found three receiver bugs that generated signals did not.
  5. FPGA: done on the remote board (above). The Cmod A7-35T build in `fpga/` has not run on a board. The PM decided on Dec 23 not to buy one; do not ask again.
  6. Outsider challenge: opened Dec 29 on the PM's word (tag and release `rtl-freeze` with `seal.json`, issue https://github.com/xiuruichen/Jane-Street-ASIC/issues/6). The PM sends `docs/process/outsider-request.md` to 1 or 2 people; picks are due Jan 7. On a pick: reply asking for the reveal, check it with `verify_pick.py`, then write only firmware and a test. Publish the result, failures included.
  7. Live reload demo (`sw/tests/live_swap.py`, `site/live.html`): the write-up, the README and the home page open with it. If a program in it changes, rerun `site/record_live_reload.py` and `docs/writeup/build_live_reload.py`.
