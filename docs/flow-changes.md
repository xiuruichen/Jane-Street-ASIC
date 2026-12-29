# What we changed in the Tiny Tapeout flow

Compared with [`TinyTapeout/ttihp-verilog-template`](https://github.com/TinyTapeout/ttihp-verilog-template), branch `cmos5l`. It applies to tag `v6-closes` ([run 51655282802](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51655282802)). Every setting is in [`src/config.json`](../src/config.json).

Tags named `submission-*` hold the same chip sources with newer documents. For `submission-rc1` the flow gave the same netlist again, byte for byte, and a GDS that differs only in its date stamps ([run 52431464102](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/52431464102)), so the results for `v6-closes` apply to it. To check any other tag, take the GDS from its `gds` run and the one from the [`v6-closes` release](https://github.com/xiuruichen/Jane-Street-ASIC/releases/tag/v6-closes), and run `python scripts/gds_same.py a.gds b.gds`.

## 1. SRAM power

The three IHP SRAM macros have their power pins on Metal4, the layer of the tile's power stripes, so the standard step cannot connect them.

- A plugin extends the stripes over the macros: [`librelane_plugin_sram_pdn.py`](../librelane_plugin_sram_pdn.py) and [`odb_stripes.py`](../odb_stripes.py), based on Ken Pettit's work, with LibreLane's [`pdn_cfg.tcl`](../src/pdn_cfg.tcl), from which we removed the macro grid. It feeds both supplies of each macro, `VDD!` and `VDDARRAY!`. Stripe pitch, spacing and offset are set to match (44.96, 3.52 and 6.15 um).
- **`ERROR_ON_PDN_VIOLATIONS` is 0.** The flow reports 318 power-grid violations. All are SRAM power pins that touch a stripe on the same layer without a via, which the checker does not accept as a connection. Our own geometry check finds a stripe of the right net on all three supplies of every macro, and none of a wrong net.
- **`ERROR_ON_ILLEGAL_OVERLAPS` is 0.** Magic reports 140 overlaps. All lie where a `VPWR` stripe crosses the gap between the `VDD!` and `VDDARRAY!` pins of one macro.

LVS is clean. The evidence and the scripts for both counts are in [`power-grid-check.md`](research/power-grid-check.md).

## 2. Checks that are off in the flow

| Step | Setting | What covers it |
|---|---|---|
| Magic DRC | `RUN_MAGIC_DRC` 0, ours | KLayout rule check in the Tiny Tapeout precheck |
| KLayout DRC and XOR | off in the template too | the same |
| Voltage-drop report | `RUN_IRDROP_REPORT` 0, ours: it fails on the SRAM macros | a separate workflow on the finished layout: 14.9 mV, or 66.4 mV with every signal toggling ([method](verification/voltage-drop.md)) |

## 3. Timing

- The clock is 60 MHz: `CLOCK_PERIOD` 16.67 ns instead of 20. There is **no custom SDC file**; the flow's default constraints apply.
- `DEFAULT_CORNER` is the slow corner. Repair margins are larger than in the template: setup 2.5 ns after placement and 1.5 ns after global routing, hold 0.35 ns after global routing. Timing and design repair also run after global routing.
- `LAYERS_RC` gives the repair tool wire capacitances fitted to our own extraction, because the technology file has no coupling between wires ([values](research/rc-correlation.md)). It changes estimates only. Signoff uses the extracted layout.
- `CELL_LIBS` points to copies of the IHP timing files in which one number differs: `default_max_fanout` is 32 instead of 8. A [test](../sw/tests/test_timing_libs.py) compares them with the originals.
- Remaining warnings in signoff: 112 slew violations in the slow corner, 3 each in the typical and fast corners, and one capacitance violation of 2 % in the fast corner, on an SRAM output. Setup and hold are met in all corners.

## 4. Placement and routing

- Macro positions are fixed, with three placement blockages beside them ([`librelane_plugin_sram_pdn.py`](../librelane_plugin_sram_pdn.py) and the settings).
- Signals use Metal2 and up (`RT_MIN_LAYER`).
- Two steps run our own scripts: [`rsz_postcts_collapse.tcl`](../rsz_postcts_collapse.tcl) removes chains of buffers that the repair tool built, and [`grt_cong.tcl`](../grt_cong.tcl) adds a congestion report.
- Synthesis uses `AREA 0`. Antenna repair may take up to 10 rounds.

## 5. Versions

| Tool | Version |
|---|---|
| LibreLane | 3.1.0 |
| PDK `ihp-sg13cmos5l` | `e73adb4045731ddec21634146d536380057f6a26` |
| tt-support-tools | `18d837117bb87eb958fb0bd8702b498aed1652f7` |
| `tt-gds-action` | `ttihp27a`, at `cb8b42247b1281559588339aa31dc0229e10a273` on the day of the run |

We pin none of them ourselves. The workflow uses the `ttihp27a` reference, which Tiny Tapeout can move.

## 6. Workflow file

[`gds.yaml`](../.github/workflows/gds.yaml) copies `rtl/` to `src/` before the build and prints more of the logs. The template's `viewer` job is gone; our site shows the layout instead.
