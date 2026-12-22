# V0 real-chip flow (branch v0-real)

The `gds` workflow hardens the real chip (`rtl/lyrebird_chip.sv`: two engines, SPI host, 2 IMEM + 1 DMEM macros) in Tiny Tapeout 8x4, not the old Hardcaml stub.

## How the pieces fit
- `src/tt_um_lyrebird.v` instantiates `lyrebird_chip` as `core`. The explicit macro instances are therefore `core.imem0`, `core.imem1`, `core.dmem` (MACROS and PDN_MACRO_CONNECTIONS in `src/config.json`). Pinout: `docs/host.md` "Chip pins", copied into `info.yaml`.
- The TT flow reads sources from `src/` only. `scripts/sync_tt_src.sh` copies `rtl/*.sv` (not `lyrebird_top.sv`, not `rtl/sim`, not `rtl/stubs`) to `src/` and regenerates `info.yaml` source_files and `PROJECT_SOURCES` in `test/Makefile`. The gds workflow runs it first, so a rebase (for example onto `engine-coder`) only needs a push; run the script locally to keep the committed copies in step.
- `src/sram_bb.v` has the black boxes for the 256x32 and 512x32 macros (skipped when SIM is defined).
- Flow recipe from `origin/v0-safe-flow` (FP3/FP4): 60 MHz (16.67 ns), Metal2 minimum routing layer (never Metal1: it breaks LVS here), GRT_ADJUSTMENT 0.15, post-GRT repair, AREA 0, bay floorplan with three placement blockages. Plugin steps: `librelane_plugin_sram_pdn.py`, `odb_blockage.py`, `grt_cong.tcl`. `ks_adder` carries `keep` on its prefix nets, so no SYNTH_KEEP_HIERARCHY_MODULES entry is set.
- `gl_test`: `test/test.py` runs `test/pin_boot/boot.py --vectors` (golden model boots two engines over SPI pins, runs UART and SPI firmware, reads status back, re-programs an engine live) and replays every clk on the gate-level netlist, comparing `uo_out`, `uio_out` and `uio_oe`. The RTL cocotb `test` job was removed; `hw.yaml` runs the same replay on the RTL (Verilator) and on the yosys-mapped netlist.

## Levers if routing fails (FP spikes, in order)
PL_TARGET_DENSITY_PCT, GRT_ADJUSTMENT, macro placement, blockage halo. Never RT_MIN_LAYER Metal1.

## Origin of ideas
Floorplan/flow config and plugin steps: `origin/v0-safe-flow`. The gate-level pin replay idea and the info.yaml pinout: codex's `real-tt` worktree (read only).
