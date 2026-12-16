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
Updated 2026-12-15 (main `e9c8986`). Plan: `docs/superpowers/plans/2026-12-10-phase2-rtl.md`. The README "Roadmap and key dates" and "Rulings and known limitations" sections are the public source of truth; keep them in sync.
- **On main:**
  - Golden model, `pasm`, ISA v1.2 spec: 1,576 tests, 1,572 pass, 0 skip, 4 strict xfails (CI run 49673529837, `d3e420a`). 66 counted firmware programs (69 `.pasm` files), 29 Hypothesis properties.
  - RTL: engine core with IN/OUT, FIFOs, WAIT, IRQ; line coder, CRC and DMEM rings as separate lockstep-tested blocks, not wired into the chip. Lockstep co-sim vs the model.
  - Formal: unbounded engine proofs (timing, reset, FIFO, non-interference), 29/29 planted faults caught (local, `7c293ac`). Mutation: 1,790 of 1,881 generated mutants killed on seven modules, 0 unclassified (CI run 49595971735); engine, host, FIFOs, rings not covered yet.
  - Centred RESYNC (`5063645`): 10BASE-T receive now tolerates +-150,000 ppm; UART odd-period bands symmetric. Manchester hunting limitation pinned by 4 strict xfails.
  - Write-up: `docs/writeup/lyrebird.md` has "Decisions made on data" and "Known limitations"; `docs/process/judge-log.md` lists the commands to check each claim.
- **In progress on branches (not on main):** pipelined fetch (`fetch-pipe`), CRC and line coder inside the engine, serial CRC absorption and bank B limited to 16 bits (`engine-coder`), real-chip harden (`v0-real`). Real-chip slow-corner setup is -3.137, -3.007 and -3.79 ns in CI runs 49543666042, 49557142055 and 49610252207 (DRT 0, LVS clean); timing is not closed. Engine area is over its 130k um2 limit on the branch; a full-chip harden decides.
- **Open risks:**
  - **Timing:** the resizer's parasitic estimate is far more optimistic than signoff, so slow-corner violations are not repaired. Next: duplicate the `exec_q` flop, one more harden.
  - **Routing:** Metal3 is the only horizontal signal layer. N=3 is unproven in a full flow. Metal1 routing breaks LVS: do not use.
  - **Formal and mutation coverage** stop at the engine contracts and seven modules; chip-level miter not done. Re-run `bash formal/run.sh` and `python3 formal/mutate.py` after engine interface changes.
  - **IR drop:** `RUN_IRDROP_REPORT` is 0 (PSM-0043, PSM-0069; looks like a flow-version issue). See `docs/research/ir-drop-question.md`; posting it is a PM action, not done.
  - **Disk and RAM:** C: has about 4.7 GB free (the WSL vhdx lives there) and RAM is shared by several agents. Hardens need about 20 GB.
- **Rulings made during execution** (also recorded in `docs/isa.md`):
  - SET imm is 16 bits; SETR writes TMR, MATCHV, MATCHM and DIV. MATCH tests the newest 16 ISR bits. Two host-loaded CRC banks, each with its own register (one bank was rejected).
  - RESYNC acc is `(period >> 1) + 128` for period > 256, else 0.
  - The line force (CFG LINE_FORCE) is queued behind buffered data. Pin priority is line, then side, then OUT/SET. The Chip applies a 2-flop input sync.
  - Non-interference claim: engine k's timing and pins are independent of other engines and the host, except via declared shared resources.
- **Tooling:**
  - PR #5 direct FIFO chain: quick judge replay 8 pass, 1 post-route skip. Host-idle UART to SPI, all 256 bytes in both RTL runs; mapped replay 63,366 cycles including four bridged bytes. Exclusive endpoint ownership required (host collision priority differs from model). Synthesized logic 302,875 um2. No DMEM rings yet.
  - `make -f test/pin_boot/Makefile mapped` runs four-state functional replay on the Yosys/ABC IHP standard-cell netlist with vendor SRAM models. CI artifact `mapped-pin-replay` contains the mapped netlist and vectors. Pre-layout, no delay annotation. Physical signoff still requires the real TT wrapper and routed design.
  - Hot reload: after UART, restart preserves OSR state. Queue the first WS2812 pixel and inject `pull block` while halted before starting. The pin test checks 24 pulses, spacing, widths and latch across two host speeds (105,012 clocks total).
  - `pin-boot` owns host integration until merged. `make -f test/pin_boot/Makefile check` verifies direct TX/RX, interrupted and burst reads, reload and all 256 gapless UART bytes at two SPI rates (438,420 pin clocks total). DMEM rings and coder datapaths still need wiring. The TT submission wrapper still targets the spike. Synthesis: 94,657 um2/engine, named shared modules 102,926/103,000 um2 (excludes chip glue).
  - WSL (`~/polyglot`) is the primary clone. `gh` is at `"/c/Program Files/GitHub CLI/gh.exe"` on the Windows side.
  - Running `wsl.exe bash -lc "..."` from Git Bash mangles `$`. Write a script file and run it: `MSYS_NO_PATHCONV=1 wsl.exe -d Ubuntu-24.04 -- bash -l /mnt/c/.../script.sh`.
  - Never two hardens at once.
- **Next steps:**
  1. Close slow-corner timing on the real chip, then `v0-safe` GDS Dec 19 (relaxed period if needed).
  2. Merge the engine-coder and fetch-pipe branches once their CI is green; wire CRC and line coder into the chip.
  3. Protocol breadth toward 125 programs, each with an independent oracle (Max Sun owns part of this lane via PRs).
  4. Rename to Lyrebird (PM-approved): one atomic rename (package, top module, docs, CI).
  5. FPGA bench (optional, bring-up after `v0-safe`); formal chip-level miter; USB and 10BASE-T on the GL netlist; post-freeze outsider challenge.
