# Judge review log

Verdicts from the Opus judge reviews (see judge-review.md), with the actions taken.

## Review #1: 2026-12-09, commit 0ec7a94 (before the Dec 12 gate)
- **Scores:** flexibility 6, novelty 6, verification 3, write-up 3, protocols 2, area/GDS 3. **Rank: middle today; top-10 potential; top-4 if Phase 2 lands.**
- **Top changes:**
  - (1) Fix ISA weaknesses before RTL:
    - MATCH should test the newest bits; it is broken for LSB-first streams.
    - The 15-bit SET limits DIV/TMR.
    - Replace the USB-named SE0/force_se0 with a generic queued force_state.
    - Use neutral CRC reset defaults, not USB.
    - Remove the lossy CRC masking.
  - (2) Make Phase 2 a vertical slice: one engine, SPI host, lockstep co-sim, UART decoded by sigrok on GL. Then replicate. DMEM becomes fixed TDM slots instead of rings, a round-robin arbiter and routing.
  - (3) Start the write-up now as a running notebook: a PIO/PRU comparison with numbers, and a log of co-sim mismatches.
- **Engine count:** 3-4 expected. Macro geometry and the PDN stripe grid decide it. Fill area with a bigger DMEM, not more engines.
- **IR drop:** the TT precheck has no IR-drop step, but PSM-0069 may be real unpowered metal. Timebox 1 day: run the upstream example with the IR-drop report on, then try the stripe-grid x-offset and FP_PDN_VOFFSET.
- **Standout demo:** post-freeze protocols (DShot, DALI, one picked by an outsider) run on the gate-level netlist of the exact submitted GDS and decoded by stock sigrok. This leads the write-up and the video.
- **Actions taken:**
  - Task ISA-v2 (the ISA fixes) is scheduled before the gate.
  - A4 adds a DMEM-size area measurement and the IR-drop investigation.
  - The Phase 2 plan becomes a vertical slice with TDM DMEM.
  - A write-up notebook starts now.

## Review #2: before the Dec 12 gate (after A3 and A4)
- **Scores:** flexibility 7, novelty 6, verification 3, write-up 2, protocols 2, area/GDS 4. **Rank: middle; top-10 potential if the Phase 2 slice lands by Dec 19.**
- **Gate verdict:** Hardcaml PASS. IR-drop criterion rewritten (see spike-results A5). Density range corrected (stdcell density in the free area). Fallback ladder added (FIFO depth 4 to 2, `PL_TARGET_DENSITY_PCT` 65-70, N = 2).
- **Top 3 changes:**
  - (1) P7-P9 (assembler plus UART/SPI firmware) before Phase 2 RTL.
  - (2) Spec and model the host regmap, the simultaneous start mask, single-step/exec, DMEM rings with host-configurable base/size, FIFO chaining (engine k `rx_fifo` feeding engine j `tx_fifo`, config-level), and fix the FIFO depth.
  - (3) Start the write-up now.
- **Penalty risks:**
  - Claimed actions that were not done.
  - Ethernet claims with no buffer path.
  - Overclaiming the bridge.
- **Actions taken:** task A5 (gate record, `EngineConfig.fifo_depth`, this log, `docs/writeup/notebook.md`); P7 expanded with item (2); the write-up notebook started.

## Review #3: 2026-12-10 (after FP2, P7a, P7b and P8)
- **Scores:** flexibility 7, novelty 6, verification 3, write-up 4, protocols 2, area/GDS 3. **Rank: middle; top-10 potential. Top-4 needs a real-engine GDS plus strong native verification.**
- **Top additions, with the action taken:**
  - (1) Lockstep harness against the Python model, with shrinking. **Planned.** The judge proposed Hardcaml Cyclesim + Base_quickcheck; after the SV switch (below) it is a Verilator persistent process driven by Hypothesis.
  - (2) Formal F1 with SymbiYosys, including a non-interference miter. **Planned** in the Phase 2 plan. The non-interference scope is stated precisely: shared resources (pins read including output-pin loopback, IRQ flags, DMEM rings and chaining) are excluded.
  - (3) Typed interfaces, hierarchy scoping and waveform expect tests (Hardcaml-specific). **Not carried over:** the RTL is now SystemVerilog; the Phase 2 plan uses per-module `stat` area budgets and shared immediate assertions instead.
  - (4) Hypothesis property tests on the model now. **DONE** (5186efc): 29 properties, all pass, no bugs found.
  - (5) `pasm --timing`. **Planned** (task T1 in the Phase 2 plan).
  - (6) A negative-results write-up plus an independence section. **Planned**; the notebook already records the IR-drop and routing failures.
  - (7) A post-freeze outsider challenge: an outsider picks a protocol after the RTL freeze, with the submitted GDS hash recorded. **Planned.**
  - (8) A bring-up plan plus a MicroPython driver (check RP2040 vs RP2350 first). **Planned**, written up as a plan only: there is no hardware purchase.
- **Red flags and fixes:**
  - The "4-macro gate green" claim covers tiny stub logic only, at 20 ns. **Fix:** the notebook and records now say "4 macros with tiny stub logic, at 20 ns".
  - Stale docs (CLAUDE.md, spec, notebook). **Fix:** synced on 2026-12-10 (this commit).
  - The plan assumed N=3. **Fix:** the plan is fixed to N=2 baseline; N=3 is a stretch gated on a lean engine and a routed harden.
  - Slow-corner timing unproven. **Fix:** the clock fallback is named (pipeline the SRAM data output plus a minimum divider of 2), decided on data.
- **PM-driven HDL ruling (2026-12-10):** the PM reopened the HDL decision and the RTL moved from Hardcaml to SystemVerilog. The Hardcaml spike passed the flow and stays in history. Reasons: execution reliability on a 5-week schedule with an AI-heavy team, native hierarchy for per-module area and congestion attribution (FP2 showed routing is the binding constraint), and the floorplan work was already Verilog. The Jane Street post states no HDL preference. This replaced the interim ruling that kept Hardcaml as backbone with an SV kill switch at Dec 19.

## Review #4 (Dec 11, 2026)

Scores: flexibility 7, novelty 6, verification 4, write-up 5, protocol breadth 5, area/physical 3. Estimate: mid-field today, top-10 potential; top-4 needs `v0-safe` on time, the line coder, CRC and resync in RTL, and a formal headline by the freeze.

Biggest risk named: the judged chip ends up as two PIO-style engines plus an SPI host, with the line coder, CRC, DMEM rings and formal results still only in the model when the freeze arrives. At review time the RTL had no assertions, and the CRC, FIFO, DMEM and SPI-target modules were port-only shells.

Changes adopted:
1. `v0-safe` stays a hard Dec 19 gate. It covers R4-R6, an N=2 harden with the FP3 recipe, UART and SPI on the gate-level netlist decoded by sigrok, precheck green, and routed slack published.
2. The line coder and CRC banks move into RTL by Dec 24. A new firmware-replay lockstep runs every firmware program against the model every clock.
3. Formal starts now instead of Dec 28: any-program 1 + `delay` timing, reset determinism, and an engine-level non-interference miter, with planted-bug kills, in CI.
4. FPGA bench bring-up starts on partial RTL as soon as the board arrives.
5. CI gates on routed timing slack, not only logic-only. A fetch-pipeline fallback is built behind a parameter, with the three firmware programs that need divider 1 re-derived for divider 2.

## What a judge can run to check each claim

Commands run from the repository root. Run `pip install -e "sw[dev]"` first. Tools for the RTL steps (Verilator, SymbiYosys, Yosys) come from `. scripts/env.sh`. CI run numbers are public: `gh run view <id>` or `https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/<id>`.

| Claim | Command | Expect |
|---|---|---|
| The model, demo, formal timing proof and lockstep build work from a clean checkout | `./scripts/judge_replay.sh` (add `full` for the whole suites) | PASS lines; the GDS step is a labelled SKIP |
| 2,117 collected, 2,113 pass, 0 fail, 0 skip, 91 deselected (divider-1 tests with a twin or a documented limit), 4 strict xfails | `cd sw && python -m pytest -q --div-min=2`; in CI: `gh run view 49893193685 --log` and search for `mode=standard` | `collected=1901 passed=1897 failed=0 skipped=0 xfailed=4 deselected=91` |
| Program count: 102 counted, 107 files | `ls sw/firmware/*.pasm`; the single counting rule, the five excluded files and the "Breadth split" table are in `docs/protocols.md`; `cd sw && python -m pytest -q tests/test_fw_catalog.py` | 107 files, 5 excluded (`uart_tx`, `uart_rx`, `ws2811_tx`, `spdif_line`, `spi_sink`); catalog test passes |
| Every program meets divider 2 (the fallback clock) | `cd sw && python -m pytest -q --div-min=2 tests/test_fw_div2.py`; CI run 49893193685 (standard mode runs at `--div-min=2`) | `KNOWN_FAIL` is empty; 0 failed |
| Centred RESYNC: 10BASE-T receive passes a fast transmitter; the old rule fails it | `cd sw && python -m pytest -q tests/test_fw_ethernet_rx.py -k "real_rate or old_resync"` | pass, including `test_old_resync_rule_would_lose_the_fast_frame` |
| RESYNC bands before and after | table "RESYNC rule change, measured bands" in `docs/protocols.md`; rule text in `docs/isa.md` ("RESYNC centring ruling") | old and new band per program |
| Manchester hunting limitation | `cd sw && python -m pytest -q -rx tests/test_fw_ethernet_rx.py -k "preamble or reversed"` | 4 XFAIL (3 odd-loss, 1 reversed polarity) |
| 10BASE-T transmit decodes in scapy and tshark | `cd sw && python -m pytest -q tests/test_fw_ethernet.py`; open `docs/ethernet/lyrebird-udp.pcap` in Wireshark | pass; FCS and UDP checksums verified |
| Engine proofs hold for any program | `. scripts/env.sh && bash formal/run.sh` | all sby tasks pass |
| The proofs catch planted bugs (29 of 29) | `python3 formal/mutate.py` | 29 killed (local result at `7c293ac`; not a CI job) |
| 22 hand-planted engine mutants are killed by lockstep | `python3 scripts/mutate.py`; in CI `gh run view 49893283065 --log` and search for `[22/22]` | 22 of 22 killed |
| Generated mutants: 1,790 of 1,881 killed, 0 unclassified | `gh run view 49595971735 --log` and search for `Raw kill rate`; to rerun: `python3 scripts/mutgen/mutgen.py plan --out plan.json`, then `run --plan plan.json --shard 0 --shards 40 --out res_0.jsonl` per shard | raw kill rate 95.2% (1790/1881); table in `docs/verification/mutations.md` |
| Nightly mutation gate status on main | `gh run list --workflow mutation --limit 5` | the run on `d3e420a` (49670719909) failed its gate with 17 unclassified survivors; read the newest run |
| N=3 test harden numbers (H7) | `docs/research/spike-results.md`, section "FP4 harden 7" | slow -1.734 ns, DRT 0, LVS clean |
| `v0-safe`: real chip closes 60 MHz | `git show v0-safe` (annotated tag, `main` 8955d69); `gh run view 49830924074 --json conclusion,headSha`; `gh run download 49830924074 -n tt_submission -D tt_sub` (the GDS); also `-n precheck_reports`, `-n gatelevel_test_results`, `-n GDS_logs` (artifacts kept until 2027-03-16). Read the STA reports (per corner) in `GDS_logs`, step directory `runs/wokwi/59-openroad-stapostpnr`; area and utilisation in `runs/wokwi/final/metrics.json` (`design__instance__area` 1,151,250 with 178,697 macros and 597,319 fill; `design__instance__area__stdcell` 375,234; `design__instance__utilization__stdcell` 0.364). Numbers also in `docs/research/spike-results.md` | gds, precheck, gl_test green; setup slow +1.154, typ +6.805, fast +10.069 ns, TNS 0; hold +0.699 / +0.345 / +0.127; DRT 0, LVS clean |
| The runs before it (why the pipelined fetch) | `gh run view 49543666042 --json conclusion,headBranch,headSha`; same for 49557142055 and 49610252207; read the STA reports in each run's `GDS_logs` artifact | branch `v0-real`, all red; setup -3.137, -3.007, -3.79 ns |
| Decided or in-progress items are not on main | `git diff origin/main origin/engine-coder -- docs/isa.md` | the diff holds the serial-CRC and bank-B text; `main` does not. The pipelined fetch is on `main` (`docs/isa.md`, "Pipelined fetch") |
| CI state of main | `gh run list --branch main --limit 10` | read the conclusions; nothing here is claimed green unless it is |
| Gate-level replay on the `v0-safe` netlist (63,366 pin cycles) | `gh run download 49830924074 -n gatelevel_test_results`, then read `results.xml`: `spi_boot_pin_replay` passes, `sim_time_ns` 1,014,104 at a 16 ns clock (`test/test.py`: 16 reset clocks, then one compare per clock); the replay is zero-delay (`test/Makefile` has no SDF) | pass; (1,014,104 / 16) - 16 = 63,366 clocks |
| Small-module mutation run failed its gate; the older runs are green | `gh run view 49708191223` (failed: 1,746 of 1,973 killed, 227 unclassified); `gh run view 49819233671` and `49595971735` (1,790 of 1,881); classification continues on branch `mutation4` | as stated |
| GDS and logs are kept outside CI retention | GitHub Release `v0-safe` on the tag (see below) | assets: `tt_submission`, `precheck_reports`, `GDS_logs`, `gatelevel_test_results` |
