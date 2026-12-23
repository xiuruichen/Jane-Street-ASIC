# Power-grid violations and illegal overlaps in the final layout

Layout run 50912969841 (tag `v1-closes`) reports 318 power-grid violations and 95 Magic illegal overlaps. The flow does not fail on either count. We checked both against the geometry and found no wrong connection.

## 318 power-grid violations

All of them are the power pins of the three SRAM macros. The Metal4 stripes lie on the Metal4 pins, on the same layer and without a via, and the connectivity check of LibreLane 3.1.0rc1 reports every such macro as unconnected.

`scripts/pdn_check.py` compares the stripes in the final DEF with the pin shapes in the macro LEF. The result is the same for each of the three macros:

| Pin | Net | Pin shapes | Shapes with a stripe of the right net | Overlap width | Overlaps with the wrong net |
|---|---|---|---|---|---|
| `VDD!` | VPWR | 36 | 19 | 2.81 um (full pin) | 0 |
| `VDDARRAY!` | VPWR | 32 | 17 | 2.81 um (full pin) | 0 |
| `VSS!` | VGND | 36 | 19 | 2.81 um (full pin) | 0 |

About half of the shapes have a stripe because the grid uses every second position (`EXTEND_STRIPES_SRAM_ARRAY_EVERY_OTHER`). The other shapes rely on the connection inside the macro.

## 95 illegal overlaps

All of them are in one place: the 6.6 um gap between the `VDD!` and `VDDARRAY!` pins, where the LEF marks Metal4 as blocked and our VPWR stripes cross from one pin to the other. `scripts/sram_gap_check.py` reads the macro GDS. In both macro sizes the only Metal4 in that gap belongs to the full-height `VDD!` and `VSS!` columns, and none is in the 32 columns where the two pins face each other. The stripes therefore join two pins of the same net and touch nothing else.

## 142 illegal overlaps in `v3-closes`

Layout run 51013766937 (tag `v3-closes`) reports 142. `scripts/overlap_check.py` compares every marker with the final DEF and the macro LEF: 48 are in the data memory, 46 and 48 in the two instruction memories. Each one lies in the same pin gap, in a column where both pins exist, under a VPWR stripe that crosses the whole gap, with no Metal4 stripe of another net over it. None is unexplained. The macros are the same, so the macro GDS result above still applies.

TT precheck (KLayout DRC, main rule table) passes on this layout.

## The same checks on `v5-closes`

Layout run 51162158236 reports 318 power-grid violations and 140 illegal overlaps. `scripts/pdn_check.py` gives the same table as above for all three macros, with no overlap of a wrong net. `scripts/overlap_check.py` explains all 140 markers: 48 in the data memory, 44 and 48 in the instruction memories. LVS is clean.

The flow's own Magic DRC, KLayout DRC and XOR steps are off. The design rule check for this layout is the one in TT precheck: the main KLayout rule table on the final GDS, which passes. That table has the front-end, metal, pin, grid and angle rules. It has no density and no antenna rules; the router checks antennas and reports 0.

## Not covered

This is a connectivity check. It does not measure IR drop; [`voltage-drop.md`](../verification/voltage-drop.md) does.
