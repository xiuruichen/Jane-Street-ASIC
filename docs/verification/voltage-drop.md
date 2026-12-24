# Voltage drop on the power grid

**Result for `v6-closes`: at the flow's default activity a cell sees at most 14.9 mV less than the chip's supply, and at most 66.4 mV less if every signal in the chip changes on every clock.** Timing is signed off at 1.08 V, which is 120 mV below the nominal 1.2 V. The drop uses 12 % and 55 % of that margin; the rest is left for the board supply and the package.

## Why we wrote our own solver

The voltage-drop step of the flow (tried with LibreLane 3.1.0rc1) stops with `PSM-0069` before it prints a voltage. It reports shorted shapes where the power stripes cross the SRAM macros. The unmodified Tiny Tapeout SRAM example fails in the same way. The layout itself is sound: LVS matches it to a netlist in which every macro supply pin is on the right net ([details](../research/spike-results.md)).

The calculation is Ohm's law on a grid, so we did it directly. The scripts are about 200 lines: [`scripts/ir_drop/`](../../scripts/ir_drop).

## Method

1. OpenROAD reads the final layout database and lists every power stripe, rail and via stack.
2. OpenROAD computes the power of every cell and macro at the fast corner (1.32 V, 60 MHz) with the extracted wires.
3. The solver builds a resistor network of about 17,000 nodes for each supply, using the sheet and via resistances that OpenROAD reports for the layout's technology. All power wires are on Metal1 and Metal4; the script stops if it finds one on another layer. It puts each cell's current on the rail at the cell's position and solves for the voltage at each node.

We do not know how the shuttle feeds the tile, so we solve three cases: supply at both ends of every stripe, at the bottom ends only and at the top ends only. The last column adds the worst VPWR drop to the worst VGND rise, even though they can be in different places.

| Activity | Power | Supply enters from | VPWR | VGND | Total, share of the 120 mV margin |
|---|---|---|---|---|---|
| flow default | 20.1 mW | both ends | 2.0 mV | 2.0 mV | 4.1 mV, 3 % |
| flow default | 20.1 mW | bottom end only | 5.5 mV | 5.5 mV | 11.0 mV, 9 % |
| flow default | 20.1 mW | top end only | 7.5 mV | 7.5 mV | 14.9 mV, 12 % |
| every signal, every clock | 98.6 mW | both ends | 9.9 mV | 9.9 mV | 19.8 mV, 17 % |
| every signal, every clock | 98.6 mW | bottom end only | 30.9 mV | 31.1 mV | 62.0 mV, 52 % |
| every signal, every clock | 98.6 mW | top end only | 33.1 mV | 33.3 mV | 66.4 mV, 55 % |

Layout: `v6-closes`. Solver run: [51680793863](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51680793863).

## Checks inside the script

- Three small cases with an answer known by hand must give that answer.
- A fourth case, a rail without vias, must be reported as an island. In the chip, every rail and stripe is connected to a supply.
- The current entering the grid must equal the current drawn, and all of the reported power must be placed on the grid.

## Limits

- This is a static (average) drop. It does not cover the short dip when many cells switch at once, or the resistance outside the tile.
- The current inside a macro is spread evenly over the supply shapes that have a stripe on top. That is about half of them, as in the Tiny Tapeout SRAM example; the others are fed inside the macro, which we do not model.
- It is not a foundry sign-off tool. It replaces "unknown" with a number that can be checked.

## Run it

The workflow [`ir-drop.yaml`](../../.github/workflows/ir-drop.yaml) does this for any layout run, given its run id. Locally, with Docker and a Python that has `numpy` and `scipy` (set `PYTHON` to choose it):

```
scripts/ir_drop/run.sh runs/wokwi <pdk>/ihp-sg13cmos5l/libs.ref/sg13cmos5l_sram/lib work
```
