# How the layout closed, and other decisions made on data

This is the detailed record behind section 7 of the [write-up](lyrebird.md). Each entry gives the measurement, the run it came
from and the decision. Numbers belong to the run they are quoted with. The current layout is in the write-up. Until Dec 22,
2026 the project files used the name Polyglot.

## Floorplan experiments

Full data: [`spike-results.md`](../research/spike-results.md).

| Spike | Design | Result |
|---|---|---|
| A3-A4 | one stub engine plus one SRAM macro | harden, precheck, gate-level green; engine area measured at 121k um2 per skeleton engine at synthesis (source: docs/research/spike-results.md A4); at most 3 macro columns on the PDN stripe grid |
| FP | 3 skeleton engines, 4 macros | placement density as predicted (63% of free area (source: spike-results.md FP)), but global routing failed |
| FP2 | same, more floorplans | Metal3 at 95-100% of derated capacity (source: spike-results.md FP2) in all three; 83k-139k DRT violations after pass 0 (source: spike-results.md FP2). Tiny logic with the same macros closes, so macros and power grid are not the cause |
| R0 | lean-engine study | one shared right-only funnel shifter instead of per-register shifters, FIFO depth 2 |
| FP3 | 2 lean engines, bay floorplan, GRT adjustment 0.15 | 1,941 DRC errors to 0, LVS clean (source: spike-results.md FP3 table H1 vs H3); official `gds` and precheck CI green at 17.2 ns |
| FP3 H2 | Metal1 as a routing layer | DRT closes, **LVS fails** (a clock-to-supply short): not used |
| FP3 H6 / FP4 H7 | 4 scaled engines, then 3 real-sized engines | route clean (DRT 0, LVS clean at N=3 for H7; source: spike-results.md FP4 harden 7). H7 fails slow-corner setup: -1.734 ns (-1.173 ns on the real fetch path) |
| H8 (planned) | hybrid N=3 with slow-corner repair | expected slack range in spike-results.md "Proposed H8"; not run at the time of writing |

H8 was not run. The engine count was frozen at two on Dec 16.

## Decisions

### Pipelined fetch (decided Dec 15; on main and in `v0-safe`)

**Status.** Done. The spec is in `docs/isa.md` ("Pipelined fetch", ISA v1.3), the model and RTL are merged, and `v0-safe` contains it. Timing closed with three more changes, below.

**What we measured.**
- H7, the N=3 test harden (on `main`, [`spike-results.md`](../research/spike-results.md) "FP4 harden 7"): DRT 0, LVS clean, slow-corner setup -1.734 ns. The real fetch path is -1.173 ns. Every top path starts at the SRAM output (clock-to-Q 5.4 to 5.5 ns), has 28 to 34 cells, and has 0.0 to 0.1 ns of wire delay.
- First real-chip harden (2 engines, SPI host, no CRC or line coder), CI run 49543666042 on branch `v0-real` at `8bd9971`: slow-corner setup -3.137 ns, TNS -1,456 ns. Typical corner +4.41 ns, fast corner +8.66 ns. Hold clean. DRT 0, LVS clean, antenna 0. The failing paths start at the instruction SRAM: 5.37 ns clock-to-output, then about 35 gates. The run ended red at the setup check. Source for the three real-chip runs: the STA reports in each run's `GDS_logs` artifact.
- Flow lever tried: let the resizer optimise at the slow corner and give slew and capacitance repair more margin. CI run 49557142055 at `ad17f46`: -3.007 ns, TNS -1,318 ns. The lever moved the result by 0.13 ns. It failed. Our reading is that the resizer's estimated wire parasitics are far more optimistic than the signoff extraction, so it sees little to repair. At that time we had not proved the cause. The capacitance fit behind `v1-closes` later confirmed it ([`rc-correlation.md`](../research/rc-correlation.md)).
- Path analysis of the fetch loop: 13.8 ns of logic after the 5.35 ns clock-to-output. The 16.67 ns period leaves no room for that.

**Decision.** Register the instruction word coming out of the SRAM. This removes the 5 ns SRAM output from every path. The fallback was named in advance (`CLAUDE.md`, risk register) and the trigger was data, not preference.

**What it costs.** At least 2 clks per tick. At 60 MHz that is 30 M instructions per second per engine at peak. The effective divider period is at least 2 clks. There is no tick on the clk right after a tick. Firmware cost, measured on `main`: with every divider clamped to 2 clks (`--div-min=2`), CI run 49893193685 (standard mode, which now runs at `--div-min=2`) shows 1,897 tests passed, 0 failed, 0 skipped, 4 strict xfails and 91 deselected. The deselected tests are the ones that need divider 1: 47 have a divider-2 twin and 44 are documented limits (`docs/protocols.md`). `KNOWN_FAIL` in `sw/tests/test_fw_div2.py` is empty. Registered-fetch edge cases are not modelled by this mode: it clamps the period only.

**Result.** CI run 49610252207 on `v0-real` at `1590875` (pipelined fetch alone): slow-corner setup -3.79 ns, TNS -408.6 ns, typical +3.86 ns, fast +8.22 ns. The SRAM path was gone from the top, but the worst path now started at the exec flag (`exec_q`), ran through about 8 ns of high-fanout buffers and decode, and ended in the ISR. Pipelining was necessary and not sufficient.

**How it closed** (data in [`spike-results.md`](../research/spike-results.md); CI run 49711531320 at `1d69ca4` showed slow +1.434 ns, then 49725967241 and the tag run below):
1. Resizer setup margin 5.0 ns. In the -3.79 ns run the resizer reported no setup violations. Its estimated parasitics were about 4.9 ns optimistic against signoff extraction (wires and buffers about 30 % slower after extraction). Raising `PL_RESIZER_SETUP_SLACK_MARGIN` and `GRT_RESIZER_SETUP_SLACK_MARGIN` from 0.5 to 5.0 ns makes it repair every path that has less than 5 ns of estimated slack. This also explains why the earlier slow-corner lever (run 49557142055) did little.
2. Four kept copies of the exec flag (`sel_dup`, `keep_hierarchy`), so one flop no longer feeds the whole decode tree.
3. `GRT_ADJUSTMENT` 0.14 instead of 0.15. Run 49711531320 had one KLayout Metal2 spacing violation (M2.b, a 0.045 um notch inside one routed net) that failed precheck. Re-routing with 0.14 removed it and moved slow setup from +1.434 to +1.154 ns.

**Final.** Tag `v0-safe` (annotated, on `main` 8955d69), CI run [49830924074](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/49830924074): gds, precheck and gl_test green. Setup worst slack at 16.67 ns: slow +1.154, typical +6.805, fast +10.069 ns, TNS 0 in every corner. Hold: +0.699 slow, +0.345 typical, +0.127 fast. DRT 0, LVS clean, instance area 1,151,250 um2 (178,697 um2 of SRAM macros and 597,319 um2 of fill included); standard cells 375,234 um2, utilisation 36.4 % (45.8 % with macros). We read the PSM-0069 power-grid message as the known flow warning: LVS passes and `ERROR_ON_PDN_VIOLATIONS` is false.

**Margin and cost.** The slow-corner margin is +1.154 ns, above our +1.0 ns goal and not large. The cost is permanent: divider 1 no longer exists.

### Centred resync: the 2-clk-slot finding (on main)

**Finding.** At 60 MHz a 10BASE-T half-bit is 3 clks. The old resync rule (`acc = period // 2` on an edge) ticked 2 clks after the edge. A transmitter that is fast by only 100 ppm then produces 2-clk slots. The next edge fell on the tick clk. A resync clk never ticks, so that slot was lost and the pairing slipped. The frame failed.

**Ruling and evidence.** New rule: `acc = (period >> 1) + 128` for `period > 256` (commit `5063645`, `docs/isa.md` "RESYNC centring ruling"). The sample now sits in the middle of 2-, 3- and 4-clk slots. Measured on the model with both rules, scanning outwards until the first failure ([`docs/protocols.md`](../protocols.md), "RESYNC rule change, measured bands"; tests in `sw/tests/test_fw_ethernet_rx.py`, including `test_old_resync_rule_would_lose_the_fast_frame`):

| User | Old band | New band |
|---|---|---|
| `ethernet_rx`, period 3 | -50 ppm to +150,000 ppm (-100 ppm fails) | -150,000 ppm to +150,000 ppm |
| `uart_rx_line`, period 5 | -2.0 % to +7.5 % | -5.0 % to +5.5 % |
| `uart_rx_line`, period 7 | -3.5 % to +7.0 % | -5.0 % to +5.5 % |
| `uart_rx_line`, period 15 | -4.5 % to +6.0 % | -5.0 % to +5.5 % |
| even periods, USB, CAN, bridge, `ethernet_rx` at DIV 5 and 7 | unchanged | unchanged |

Sign: a positive value is a slow transmitter. The measure of a band is its worse side, and that improves at every period. The slow side shrinks by 0.5 to 2.0 points at odd periods. We accepted that. The specified +-4 % of `uart_rx_line` now holds at every period; before, it did not hold at period 5 or 7. We also checked, by counting resync calls at run time, which programs use RESYNC: `uart_rx_line`, the UART-I2C bridge, `usb_ls_ep0`, `ethernet_rx` and the CAN reference. Four others never call it. The RTL implements the rule (`rtl/divider.sv`), and lockstep compares it with the model.

### Serial CRC absorption

**Status.** Done. The CRC absorbs 1 bit per clk. If an RX bit arrives while a TX CRC absorption is pending, the model raises. It has been in the chip since tag `v1-closes`.

**Evidence.** The first version with CRC and line coder inside the engine (`e8b1e4d`, local synthesis) was too large and too slow: engine 143,175 um2 against a 130k limit, and logic-only slack 0.059 ns (0.918 ns to the PC address) against a floor of 3.0 ns. CI on that commit was red. The slow path was the instruction output through decode and stall terms into the output queue. Serial absorption is one of the area and path cuts that followed. We have not recorded the saving of this cut alone, so we do not quote one. The engine reached 136,210 um2 at `b869e01` after all cuts, still over the limit; a full-chip harden decides the limit.

### Bank B limited to 16 bits

**Status.** Done. The host write fails above width 16 and the assembler rejects it.

**Evidence.** Rule set beforehand: take the cut only if it saves at least 8k um2 in total. The branch measured a saving of 13.6k um2. USB needs both banks (see the next item), and neither of its CRCs is wider than 16 bits, so the cut costs no firmware.

### One CRC bank rejected

Considered: a single bank, to save area. Rejected on firmware evidence. `usb_ls_ep0` runs CRC5 in bank A and CRC16 in bank B within one packet, and `wiegand` uses bank B. One bank cannot hold both configurations at once. A shared CRC register that loses bits on a bank switch was already a finding of an earlier judge review, so we did not go back to it.

### 16-bit line buffers rejected

Considered: 16-bit TX and RX line buffers, to save flops. Rejected because `OUT LINE` takes up to 32 bits in one instruction, and a 16-bit buffer would change what that instruction does. We did not record a saving for this cut.

## After `v0-safe`

| Tag | What was added | Setup slack, slow corner, 16.67 ns |
|---|---|---|
| `v0-safe` | two engines, SPI host, pipelined fetch | +1.154 ns |
| `v1-closes` | line coders, CRC units and memory rings; wire capacitance fitted to our own extraction ([`rc-correlation.md`](../research/rc-correlation.md)) instead of the 5 ns margins | +0.097 ns ([run 50912969841](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/50912969841)) |
| `v2-closes` | library fanout limit 32 instead of 8 ([`src/lib`](../../src/lib/README.md)), wider repair margins | +1.105 ns ([run 50986491465](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/50986491465)), one antenna violation |
| `v3-closes` | more antenna repair after detailed routing | +1.105 ns, no antenna violation ([run 51013766937](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51013766937)) |
| `v4-closes` | the Manchester receiver corrects its own bit alignment | +0.667 ns ([run 51095223336](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51095223336)) |
| `v5-closes` | same RTL; buffer chains collapsed during repair ([`rsz_postcts_collapse.tcl`](../../rsz_postcts_collapse.tcl)) | **+1.585 ns** ([run 51162158236](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51162158236)) |
| `v6-closes` | same RTL and settings; LibreLane 3.1.0 instead of 3.1.0rc1, as Tiny Tapeout requires. The netlist differs only in antenna diodes and in fill and decap cells | +1.574 ns ([run 51655282802](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51655282802)) |

### Collapsing the repair tool's own buffer chains

**The problem.** OpenROAD's `repair_timing` inserts buffers named `rebuffer`. It can place one behind another, each driving only the next, and it does not take them out again. In `v4-closes` the worst path of the chip ran through 47 of them in a row. Slower logic was not the cause: the tool had built the critical path itself.

**The change.** Our replacement for LibreLane's repair step after clock-tree synthesis runs setup repair, removes every `rebuffer` whose only load is another buffer, and runs setup repair again on the shortened paths. The last buffer of a chain stays, because it drives the real loads. Then hold repair runs as before.

**The measurement.** Both layouts have the same RTL, and the only change in the flow is this step.

| | Stock step (`v4-closes`) | With collapse (`v5-closes`) |
|---|---|---|
| Setup slack, slow / typical / fast corner | +0.667 / +6.342 / +9.636 ns | **+1.585 / +6.949 / +10.049 ns** |
| Hold slack, slow / typical / fast corner | +0.835 / +0.524 / +0.203 ns | +0.814 / +0.497 / +0.232 ns |
| Longest buffer chain after the last repair | 49 | 9 |
| `rebuffer` cells after this step | 347 | 283 |
| Logic cell area | 602,308 um2 | 604,533 um2 |
| Slew violations, slow / typical / fast corner | 114 / 1 / 2 | 113 / 2 / 3 |
| Capacitance violations | 0 | 1 pin, 2 % over its limit |

This is one pair of layouts, not a statistic: placement noise is part of the 0.92 ns. The chain length is the direct effect. The step does not depend on our design, only on the `rebuffer` name and the cell library's buffer prefix, so other designs that use this flow can try it.

## Lessons for other designs on this process

**Routing is the limit, not area.** Signals may use Metal2 to Metal4 only, so Metal3 is the only horizontal layer. Our first three-engine floorplan filled 63 % of the free area, as predicted, and could not be routed: Metal3 was at 95 to 100 % of its usable capacity. That result set the engine count to two.

**The process files leave out about half of the wire load.**

- *Symptom.* The timing repair tool reported +0.82 ns and stopped. The final extraction then found -3.63 ns on the same netlist.
- *Cause.* The technology file has no coupling between neighbouring wires. On Metal3 it gives 0.92 × 10⁻⁴ pF/µm; a fit to 23,013 extracted nets gives 2.15 × 10⁻⁴ pF/µm.
- *Fix.* We put the fitted values into the configuration. The tool's own estimate becomes -4.03 ns, so it sees the problem and repairs it.

Any dense design on this process can use the same few lines ([method and values](../research/rc-correlation.md)).

A second default hurt in the same way. The cell library asks for at most 8 loads per output, and that silently overrides the flow's own setting. Raising it to 32 improved the estimated slack before routing from +0.26 to +1.50 ns ([commit with the measurement](https://github.com/xiuruichen/Jane-Street-ASIC/commit/90f6e7e)).

**Area-first synthesis turns fast adders back into slow ones.** The option that made the logic small enough to route also rebuilt our 32-bit adder as a ripple chain, 4.17 ns long. Writing a prefix adder out by hand and marking each node `keep` cut that to 1.76 ns.

**The repair tool can build the critical path itself.** See the [section above](#collapsing-the-repair-tools-own-buffer-chains).

**When the voltage-drop tool fails, solve the grid yourself.** The flow's own step stops on a false short at the SRAM macros, in our chip and in the unmodified Tiny Tapeout SRAM example. We extract the power grid and the power of every cell from the layout, and a script of about 150 lines solves the resistor network. It works on any layout run ([`voltage-drop.md`](../verification/voltage-drop.md)).

**The result can be rebuilt.** We ran the whole flow on two commits with the same RTL. Both runs produced the same final netlist, byte for byte (SHA-256 `a74e8d46…`; runs [51632613488](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51632613488) and [51655282802](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51655282802)). The layouts match too: the GDS files, 4.6 million records each, are equal in everything but the date stamps ([`gds_same.py`](../../scripts/gds_same.py)). An earlier release of the flow (tag `v5-closes`) gave a netlist that differs only in antenna diodes and in fill and decoupling cells.

## Where the logic goes

After synthesis, before the layout tools add buffers:

| Part | Area | Share |
|---|---|---|
| Two engines | 0.276 mm² | 69 % |
| of which line coders, CRC units and clock dividers | 0.070 mm² | 17 % |
| Host interface: SPI and configuration registers | 0.076 mm² | 19 % |
| Memory rings and host access to memory | 0.044 mm² | 11 % |
| Pins, synchronisers and the rest | 0.006 mm² | 1 % |

The units that PIO does not have take a quarter of each engine. Layout then grows the logic by half, from 0.403 to 0.605 mm². Most of that is 0.171 mm² of buffers that fix setup and hold times.
