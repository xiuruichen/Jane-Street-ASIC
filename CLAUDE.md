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
- **RTL freeze is Jan 12.** Protocols added after the freeze prove flexibility.
- **Chip top and Dec 19 layout (PM, Dec 15):** Claude owns the chip top and the `v0-safe` layout, taken over from Codex. PR #5's pin-boot work is integrated through branch `v0-real`; PR #5 itself is not merged as is.
- **Competitive audit is private (PM, Dec 15):** `docs/research/competitive-audit.md` is removed from the repo and ignored by git. The log is kept outside git. Public docs say only that it is kept privately.
- **Docs-only pushes skip the chip workflows (PM, Dec 15):** `paths-ignore` on gds, hw, sw, coder, host, formal, test, fpga and r4verify. `docs/isa.md` (read by `gen_hw --check` and `test_gen_hw`) and `docs/info.md` (Tiny Tapeout) still trigger them. docs and site keep running. Put `[skip ci]` in docs-only commits anyway.
- **Pipelined fetch (decided Dec 15 on data):** a registered instruction word, at least 2 clks per tick, 30 M instructions/s per engine at 60 MHz. This is the fallback named above. It is in progress on branches, not on `main`.

## Environment notes
- Builds must run in **WSL2 Ubuntu 24.04**, inside the WSL filesystem (`~/...`), never in OneDrive or `/mnt/c`.
- Tools: Docker, oss-cad-suite (yosys, Verilator, SymbiYosys, iverilog), Python with Hypothesis and cocotb, sigrok-cli, scapy, tt-support-tools and LibreLane (CI uses 3.1.0rc1) with the `ihp-sg13cmos5l` PDK. opam/OCaml/hardcaml stay installed from the spike but are no longer needed.
- Line endings are LF, enforced by `.gitattributes`.

## Current state
Updated 2026-12-24 (main). Plan: `docs/superpowers/plans/2026-12-10-phase2-rtl.md`. The README status table and section 9 of the write-up are the public source of truth; keep them in sync.
- **The submission build moves to LibreLane 3.1.0 (decided Dec 24).** Tiny Tapeout's action now says LibreLane "must be >= 3.1.0 for ihp-sg13cmos5l", and `v5-closes` was built with 3.1.0rc1. Run 51632613488 (b1e3d76, 3.1.0) is green: setup slow +1.574 ns, hold +0.234 ns, DRT 0, LVS and antenna clean, precheck and gate-level test pass. Its netlist (SHA-256 `a74e8d46...`) differs from `v5-closes` only in antenna diodes and in fill and decap cells. Run 51655282802 (f8f9cbb) is the submission candidate and should give the same netlist and the GDS content hash `93576d42...` (`scripts/gds_same.py`). When it is green: run `gl-firmware` and `ir-drop` on it, tag and release it, then change every number, run id and hash in one pass (README, write-up, `gate-level.md`, `voltage-drop.md`, `judge-replay.md`, `scripts/judge_replay.sh`, `env.md`, the default run ids in the `gl-firmware`, `ir-drop` and `blind-round` workflows, site, film). Until then the public numbers are those of `v5-closes`, described next.
- **Blind round done:** 15 of 16 passed on the first try; the 16th failed through a fault in its test (`docs/process/blind-round/results.md`; workflow `blind-round` repeats it).
- **OPEN, look at this first: the RTL and the model disagree in one random test.** Branch `chip-scoreboard` (26acade, `test/chip_random/`), family A, seed 4: reading host register 0x15C (engine 0 TX_HEAD) returns 4 in the model and 2 in the RTL, with the TX ring full (base 0, size 7). Seeds 5 and 7 also differ. The test writes ring base, ring size and RX_DEST at random, so it may break the host rules in `docs/host.md`. Not minimised yet. Decide whether the RTL, the model or the document is wrong before tagging or submitting a build. Reproduce: `cd ~/scoreboard/test/chip_random && PYTHONPATH=~/scoreboard/sw:. ~/polyglot/.venv/bin/python campaign1.py ~/scoreboard-build/vsim_clean 0 8 --steps 60`. Family B (legal traffic, 8 seeds, 1.86 million clocks) has no mismatch. Planted faults and the isolation campaign are not done.
- **Firmware branches, nothing merged yet:**
  - `fw-merge`: POCSAG is reviewed and passes on the model, RTL and gates (1,819,154 clocks each). One early timing failure of its test was never reproduced or explained.
  - `fw-rev1` (SMPTE LTC, IRIG-B, ISO 7816) and `fw-rev2` (RDM, Joybus, MIL-STD-1553, ARINC 429): reviews with known defects in progress. Merge only programs reported as CLEARED.
  - `fw-rtl433`: two radio formats checked by rtl_433, in progress.
  - `fw-e`: the blind programs as 15 library files, all passing. Before merging: its tests skip without the `gl_shadow` plugin and an RTL binary, and CI treats a skip as a failure, so the `sw` workflow needs a step that runs them with both. Several are variants of buses that we already count.
  - Not merging from `fw-a`: hub75_row, sbus_tx, knx_tp1_tx.
- **Verification branches in progress:** `sdf-sim` (gate simulation with delays), `formal-join` (machine proof of the isolation join; also settles the planted-bug count, 41 in `formal.md` against 46 in the README and write-up).
- **The full chip closes and is accepted (`v5-closes`).** Tag `v5-closes` (layout of 194abea, CI run 51162158236) is the build to submit: slow-corner setup +1.585 ns at 16.67 ns, holds clean, DRT 0, LVS clean, antenna 0, precheck and gate-level test green. Run 51217071471 rebuilt the identical netlist (SHA-256 `ba8c7c1f37e3...`). So did run 51240999456 on main (6314f15), and its GDS is identical except for date stamps (`scripts/gds_same.py`), so the latest gds run on main can be submitted. GitHub release `v5-closes` keeps all artifacts of the accepted run. On Dec 23 Tiny Tapeout's `tt-gds-action@ttihp27a` moved from LibreLane 3.1.0rc1 to 3.1.0; gds run 51632613488 (Dec 24) is the first on the new version: compare its netlist hash and signoff numbers before relying on it. Fallbacks: `v4-closes` (610c87b, run 51095223336) and `v3-closes` (d77ea9c, run 51013766937).
  - Known in that build, not blocking: 113 slow-corner slew violations and 1 maximum-capacitance violation (`imem0` `A_DOUT[16]`, 65.3 fF against 64). See write-up section 9.
  - Timing work is over. `rsz_postcts_collapse.tcl` removes the repair tool's own buffer chains; the history is in `docs/writeup/timing-history.md`.
  - All 107 program files replay on that netlist without a difference: 1,282 runs, 587 million clocks (`gl-firmware` run 51246724000).
- **Branches:** `final` is the integration branch for the submission. Before any merge to main, compare the files with the path filter in `gds.yaml`, so that it does not start a second harden. `timing-cuts` is parked. Do not merge `mutation4`: one commit holds 249 MB of generated files.
- **Programs:** 102 counted programs in 60 families (107 `.pasm` files), target 125.
- **Verification:** formal contracts and mutation results are in `docs/verification/mutations.md`. Generated campaign on the frozen RTL: 3,229 of 3,474 mutants killed, 245 classified as equivalent (CI run 51169400944 plus 36 closed by new checks in `test/lockstep/coder/spec.py`).
- **Open risks:**
  - **Routing:** Metal3 is the only horizontal signal layer and N=3 is unproven in a full flow, so N=2. Metal1 routing breaks LVS: do not use.
  - **Area:** the engine limit is 145,200 um2 for N=2 (`scripts/area_budget.py`), set from a build that closes. The engine is at 144,919 um2, so new engine logic needs a matching cut.
  - **Formal and mutation coverage:** chip-level miter not done. Re-run `bash formal/run.sh` and `python3 formal/mutate.py` after engine interface changes.
  - **IR drop:** the flow step stays off (`RUN_IRDROP_REPORT` 0, false short at the SRAM macros). Use the `ir-drop` workflow with the gds run id instead: `v5-closes` drops 14.9 mV at default activity and 66.4 mV with every signal toggling, against a limit of 120 mV (`docs/verification/voltage-drop.md`).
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
  5. FPGA bench: `fpga/` builds a Cmod A7-35T bitstream with openXC7 in CI (12,866 of 20,800 LUTs, 42.2 MHz, so it runs at 40 MHz) with a USB bridge and self-test. The PM decided on Dec 23 not to buy a board; do not ask again. A borrowed Cmod A7-35T would do, or a Basys 3 (same FPGA part, needs a new pin file).
  6. Outsider challenge: the PM lines up 1 or 2 outsiders for shortly after Jan 12. Send them `docs/process/outsider-request.md`. Before that: tag `rtl-freeze`, publish the seal, open the GitHub issue.
  7. Live reload demo (`sw/tests/live_swap.py`, `site/live.html`): the write-up, the README and the home page open with it. If a program in it changes, rerun `site/record_live_reload.py` and `docs/writeup/build_live_reload.py`.
