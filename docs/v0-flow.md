# v0-safe flow (FP3/FP4 recipe on main)

Branch `v0-safe-flow`. This ports the hardening recipe proven in the FP3 spikes (`docs/research/spike-results.md`, sections FP3 and FP3 harden 6) to the main repository, with the current Hardcaml stub wrapper as a placeholder top. It is a flow change only: no RTL of the real chip is touched.

## What the recipe sets (src/config.json)
- CLOCK_PERIOD 16.67 (the 60 MHz signoff target), Metal2 as the minimum routing layer (no Metal1: the H2 LVS short is undiagnosed), GRT_ADJUSTMENT 0.15.
- Post-GRT resizer timing and design repair on; hold margin 0.15; setup margins 0.5 (post-placement and post-GRT); MAX_TRANSITION_CONSTRAINT 0.75.
- SYNTH_STRATEGY "AREA 0", with `ks_add32` kept as its own module (SYNTH_KEEP_HIERARCHY_MODULES). The area-first ABC pass otherwise turns a prefix adder into a long ripple-like chain, so `ks_add32` (in the FP4 branch, `src/ks_add.sv`) marks every prefix node `keep`. The key is harmless while no module of that name exists (yosys only warns).
- Bay floorplan: macros on the PDN stripe grid, IMEM macros in the bottom row (orientation FS), the DMEM top right (orientation N), top-left corner free for the I/O pins. Three placement blockages remove the dead-end slivers beside the macros (`FP2_PLACEMENT_BLOCKAGES`).
- The plugin steps in `librelane_plugin_sram_pdn.py` (power stripe extension, `Project.PlacementBlockage` with `odb_blockage.py`, `Project.GlobalRoutingCongestion` with `grt_cong.tcl`) are enabled through `meta.substituting_steps`.

## What main needed from fp3-spike / fp4-hybrid (all in this branch)
1. `src/config.json`: the settings above, the 3 MACROS and PDN_MACRO_CONNECTIONS, and the blockages.
2. `librelane_plugin_sram_pdn.py`: the `PlacementBlockage` and `GlobalRoutingCongestion` steps; `odb_blockage.py`; `grt_cong.tcl`.
3. `src/sram_bb.v`: the 512x32 macro black box. `test/sram_model/RM_IHPSG13_1P_512x32_c2_bm_bist.v` and the Makefile entry: the behavioural model for RTL and gate-level simulation.
4. `src/tt_um_polyglot.v`: placeholder instances for the second IMEM and the DMEM.
5. `src/pdn_cfg.tcl` and `odb_stripes.py` are unchanged (identical on both branches).
6. Not ported (belongs to the real chip): the spike harness `fp_top.v`, `engine_hyb.sv` (a copy of `rtl/engine.sv` with the ALU adder replaced by `ks_add32`), `filler.v`, and copies of `rtl/*.sv` under `src/` (the TT flow reads sources from `src/` only, so R5 must list real RTL files in `info.yaml` source_files and in `PROJECT_SOURCES` of `test/Makefile`).

## What R5 must provide
- The chip top still named `tt_um_polyglot` with the standard TT ports, with the macros instantiated at the paths set in MACROS and PDN_MACRO_CONNECTIONS. Today these are `core.imem0` (inside the Hardcaml core), `imem1` and `dmem` (top level of the wrapper). R5 should instantiate them explicitly and by name as `imem0`, `imem1` and `dmem` (not in generate blocks), then update the three paths here to match. N=3 adds `imem2` at x 1262.24 with the others shifted left (FP4 layout: imem0 363.04, imem1 812.64, imem2 1262.24, dmem 1262.24 / 514.08).
- Macro types: `RM_IHPSG13_1P_256x32_c2_bm_bist` per engine, `RM_IHPSG13_1P_512x32_c2_bm_bist` for DMEM.
- The real Kogge-Stone adder module: use the `ks_add32` module from the FP4 branch (or any module renamed in SYNTH_KEEP_HIERARCHY_MODULES), and do not rely on the AREA 0 ABC pass to build a prefix adder.
- The sim path: the real chip must also compile in cocotb against `test/sram_model` including the 512x32 model.

## Open items
- H7 (hybrid N=3, real engine) decides whether 16.67 ns closes with the real decode path; if not, CLOCK_PERIOD here needs raising until the SRAM-output decode is pipelined.
- The `test` and `gl_test` jobs run the existing cocotb tests against the stub; they judge this branch only through the stub outputs.
