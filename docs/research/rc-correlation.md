# Wire RC correlation: why the resizer stopped too early

Date 2026-12-21. Data: full-chip harden run 50113538636 (RTL 689717d, LibreLane 3.1.0rc1, slow corner, 16.67 ns).

## Symptom
The timing repair after global routing reported slow setup +0.82 ns with no violations. After detailed routing and RCX extraction the same netlist was at -3.63 ns (TNS -943 ns). Earlier runs showed the same gap (about 4.9 ns, `spike-results.md`), and it was covered with a blanket 5 ns resizer margin.

## Cause
`LAYERS_RC` is empty for this PDK, so OpenROAD takes the wire capacitance from the tech LEF. The LEF values hold area and edge capacitance only. They have no coupling to neighbouring wires, and on this densely routed design coupling is a large part of the load.

| Layer | C in tech LEF (pF/um) | C fitted to our extraction (pF/um) | R in tech LEF (kohm/um) | R fitted (kohm/um) |
|---|---|---|---|---|
| Metal2 | 0.93e-4 | 1.72e-4 | 5.15e-4 | 5.23e-4 |
| Metal3 | 0.92e-4 | 2.15e-4 | 5.15e-4 | 5.17e-4 |
| Metal4 | 0.92e-4 | 1.70e-4 | 5.15e-4 | 5.14e-4 |

Method: least squares over 23,013 nets longer than 10 um, routed length per layer (final DEF) against total net C and R (SPEF). The resistance fit was not constrained and lands on the LEF values (vias 20.1 ohm against 20), which checks the method.

## Check
OpenSTA in OpenROAD on the post-repair database of the same run, global-route parasitics, slow corner. Only the capacitance differs:

| Wire capacitance | Setup WS | TNS |
|---|---|---|
| Tech LEF | +0.82 ns | 0 |
| Fitted | -4.03 ns | -1159 ns |
| Signoff (RCX on the routed design) | -3.63 ns | -943 ns |

## Change
`src/config.json` sets `LAYERS_RC` to the fitted values for every corner. The setup margins go from 5.0 ns to 1.0 ns (after global routing) and 1.5 ns (after CTS), and the slew and capacitance repair margins to 10 %, because they no longer stand in for missing load.

The fit is an average for this routing density. Refit it if the floorplan or the utilisation changes much.
