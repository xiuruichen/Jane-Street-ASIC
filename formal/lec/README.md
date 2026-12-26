# The final netlist equals the RTL

This folder proves, with solvers and without simulation, that the final routed netlist of the build to submit
(`v6-closes`) does the same thing as the SystemVerilog it was made from. The proof goes from the RTL directly to the
netlist after routing, and the scripts read only these two designs, the PDK's cell models and `state_map.json`. Some
entries of that map (the state codes and the copied flops) were found by reading the synthesis log and the netlist after
synthesis of the same run (SHA-256 `b5a1daafb402a7b8acc9113cc6dee0cac74754090c3eeb7ab99aaa9729e16d24`). They are hints,
and a wrong hint can only make the proof fail.

| | |
|---|---|
| RTL | `src/` at commit f8f9cbb, the file list and order of `info.yaml`, no defines, no parameters (the layout run has `VERILOG_DEFINES` and `SYNTH_PARAMETERS` empty; the sources test only `LYREBIRD_SIM`, `FORMAL`, `F_NI`, `F_RESET`, `SIM` and `YOSYS`) |
| Netlist | `tt_submission/tt_um_lyrebird.v` of gds run 51655282802, SHA-256 `a74e8d4616443ff830475f4fa19f88fa6e8b9849b1279dffc7cae9f998abd719` |
| Cells | `sg13cmos5l_stdcell.v` and `sg13cmos5l_udp.v` of the PDK version of that run, `e73adb4045731ddec21634146d536380057f6a26` |
| CI | workflow `lec`: jobs `prove`, `sat` and `controls` |

## Result

| RTL read by | Undefined values in the RTL | Solver | Proved |
|---|---|---|---|
| Yosys | read as 0 | ABC | 9,037 of 9,037 |
| Yosys | read as 0 | Yices, each obligation alone | 9,037 of 9,037 |
| Yosys | any value, under the two conditions below | ABC | 9,038 of 9,038 |
| slang | any value, under the two conditions below | ABC | 9,038 of 9,038 |

No obligation is left out, and none is assumed. The obligations are:

| Class | Count | What must hold |
|---|---|---|
| output | 24 | each chip output (`uo_out`, `uio_out`, `uio_oe`) is the same |
| flop | 2,830 | each flop loads the same next value |
| constant | 10 | RTL flops that synthesis removed as constant 0 stay 0 |
| one-hot register | 2 | the SPI state register, 2 bits in the RTL and 3 in the netlist, loads the same state |
| invariant | 10 | the netlist state stays legal: one-hot (1), copies equal to their originals (6), `hlen_q` (3) |
| flop clock | 2,842 | every clock pin of a netlist flop is `clk`, through the clock tree |
| flop reset pin | 2,842 | the asynchronous reset pin of every netlist flop is inactive (the RTL has a synchronous reset) |
| SRAM pin | 464 | every input pin of the three SRAM macros is the same: address, data, masks, enables, clock, delay and self-test |
| reset | 13 | three clocks with `rst_n` low put the netlist in a legal state, whatever state it powered up in |
| definedness | 1 | condition 1 below is kept (only where undefined values are free) |

## What is proved

Both designs are cut at every flop and at the SRAM macros. The inputs of what is left are the chip inputs, the outputs of
the flops and the outputs of the SRAMs. The solver then shows, for every value of these inputs, that both sides compute the
same outputs, the same next state and the same SRAM inputs. By induction over the clocks, the two chips cannot differ at
any later time. There is no bound on the number of clocks.

This needs a map from the state of the netlist to the state of the RTL (`state_map.json`):

- 2,830 RTL flops have one netlist flop each, matched by name. 17 of them have another name in the netlist (`renamed`).
- 2 RTL flops hold the SPI state, which synthesis recoded to 3 one-hot flops.
- 10 RTL flops are constant 0 and have no netlist flop.
- 30 RTL flops (bits 8 to 12 of three registers in each engine, for pins the chip does not have) drive nothing. They are
  free variables, so the proof also shows that no obligation depends on them.
- 6 netlist flops are copies of a read pointer that synthesis added.
- 3 netlist flops (`hlen_q`) hold a value that is a function of the state in the RTL (a table that synthesis moved behind
  a register).

That is 2,872 RTL flops and 2,842 netlist flops. **The map is not trusted.** The script stops if any flop on either side is
missing from it or used twice, and a wrong pair can only make the proof fail.

## Assumptions

1. **Undefined values.** The RTL indexes arrays of two engines with 2-bit numbers, and SystemVerilog leaves the result
   undefined when the number is 2 or 3. Synthesis may put anything there. The proof treats this in two ways:
   - With every undefined value read as 0, everything is proved for all states. The netlist is therefore one of the
     behaviours that the RTL allows, without any condition.
   - With every undefined value left free, everything is proved under two conditions, so there the RTL allows only one
     behaviour. Condition 1 is on the chip's own state (the ring slot counter is not 3, waiting requests are for engine 0
     or 1). It holds after reset and is kept, which is proved. Condition 2 is for the host: `RX_DEST` names no engine above
     1, as `docs/host.md` requires. Without the conditions, 426 obligations depend on
     an undefined value (checked once by hand with ABC and Yices, not in CI).
2. **Reset.** `rst_n` is low for at least three clocks after power-up. No initial value of any netlist flop is assumed.
   The RTL gives flops without a reset no initial value, so any value is allowed there. The proof compares the netlist
   with the RTL that starts, still in reset, from the state the map gives. For the 10 constant flops that value is 0.
3. **SRAM macros.** They are black boxes: both sides contain the same three macros, get the same inputs and so return the
   same outputs. What a macro does inside is not looked at.
4. **Cell models.** The logic cells are the PDK's own Verilog, without the timing blocks. The two table primitives are
   rewritten as expressions, and all 51 cell types are compared with the PDK originals over all input values. The flops
   are cut points, and `cells.py` checks their description in the PDK's liberty file.
5. **Tools.** The proof trusts the readers (Yosys; slang as a second one for the RTL), the translation to gates by Yosys,
   `miter.py` and a solver. Synthesis also used Yosys to read the RTL. The run with slang is there so that a reading error
   of Yosys cannot hide on both sides.

## Not covered

- Timing. The proof is about logic values at the clock edge (see `test/sdf` and the timing reports).
- The step from this netlist to the GDS file. That is the LVS check of the layout run.
- The contents and the inside of the SRAM macros, analogue behaviour, and metastability at the input synchronisers.
- Whether the RTL is what we wanted. That is the job of the other proofs and tests (`docs/verification/`).
- The pads and the Tiny Tapeout multiplexer around the design. The netlist has the design's own 43 logic pins only. All 24
  outputs are driven, including those the design holds constant.
- Power pins. The netlist without power pins is used.

## Planted faults

`controls.py` plants 11 faults in the final netlist, one at a time. The script lists the obligations each one must break,
taken from what the changed cell drives. A fault counts only if exactly those fail and Yices gives a counterexample for each.

| Fault | Obligations that fail |
|---|---|
| a NOR2 becomes a NAND2 | 1 |
| inputs A0 and A1 of a multiplexer swapped | 1 |
| one gate input stuck at 1 | 1 |
| two flops get each other's D | 2 |
| data memory address bits 2 and 3 swapped | 2 |
| one bit of the recoded state register stuck at 0 | 2 |
| a duplicated flop loads something else | 1 |
| the reset pin of one flop at 0 | 1 |
| one flop on another clock | 1 |
| the reset synchroniser never sees the reset | 2 |
| the self-test input of the data memory switched on | 1 |

The faults run against the RTL read by Yosys with undefined values read as 0, the first row of the results. They are not
repeated for the other rows.

Three more netlists must be refused before the proof starts: a net with two drivers, a cell model defined inside the
netlist file, and a missing gate.

## Run it

```
formal/lec/run.sh NETLIST CHECKOUT STDCELL OUTDIR [prove|sat|controls]
```

It needs the OSS CAD Suite (2026-12-09 in CI). `prove` takes about a minute and less than 1 GB of memory. `NETLIST` is in
`tt_submission.zip` of the release `v6-closes`, and `CHECKOUT` is a checkout of f8f9cbb.

| File | Job |
|---|---|
| `run.sh`, `gate.sh` | the whole flow; the netlist part of it |
| `cells.py`, `ihp_mux.v` | checks of the raw netlist file, cell models and their comparison with the PDK |
| `gold.ys` | RTL to gates without optimisation |
| `state_map.json`, `miter.py` | the state map; builds the obligations and checks drivers, loops and coverage |
| `prove.py`, `sat.py` | the two provers |
| `controls.py` | the planted faults |
