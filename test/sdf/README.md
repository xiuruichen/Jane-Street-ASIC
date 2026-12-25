# Gate-level simulation with real delays

The gate-level replay in `test/gl` checks what the gates compute. It gives every gate no delay at all. The simulation
here gives every gate, every wire and every memory the delay that was extracted from the finished layout, runs the chip
at 60 MHz, and checks that it still does what the golden model says. The cell models check set-up and hold times while
it runs.

Static timing analysis (STA) already covers every path, with margins. This simulation is a second opinion by other
means: another program, real programs as stimulus, and the reset and start-up of the memories included.

## What was run

Layout: release `v6-closes` (gds run 51655282802, LibreLane 3.1.0). Simulator: OSS-CVC 7.00b, commit 1c5e043,
as an interpreter (`+interp`). Clock period 16.67 ns.

All runs were made on GitHub, workflow `sdf`, run 51689586257:

| Program | Clocks per corner | Slow (1.08 V, 125 C) | Typical (1.20 V, 25 C) | Fast (1.32 V, -40 C) |
|---|---|---|---|---|
| `spi` | 22,596 | 0 mismatches, 0 violations | 0, 0 | 0, 0 |
| `i2c` | 48,136 | 0, 0 | 0, 0 | 0, 0 |
| `both` | 60,000 | 0, 0 | 0, 0 | 0, 0 |

That is 130,732 clocks per corner, 392,196 in total, in 1.5 to 4 minutes per run.

| Input file | SHA-256 |
|---|---|
| netlist | `a74e8d4616443ff830475f4fa19f88fa6e8b9849b1279dffc7cae9f998abd719` |
| delays, slow | `c5d707f32ae5ee063458a34edb8736c2d532c1c275b361627be03b795a23cf27` |
| delays, typical | `e8f1603ff91111b3a37f3a6fb133cb449d52385987ba4e5bdcb664d411fb15d5` |
| delays, fast | `8016434a09a61cff6c4f517626f0d6785d44dc93724fec6e9e0a7ef2b8f418ef` |

"Mismatches" compares all 24 output bits (`uo_out`, `uio_out`, `uio_oe`) with the golden model in every clock of the
program. The first 16 clocks of a run, 8 in reset and 8 idle, are simulated but not compared; the timing checks are active
in them too. An unknown value (X) counts as a mismatch. The programs are loaded, started and served through the SPI host pins, as on the
real chip:

- `spi`: SPI controller at 10 MHz on one engine.
- `i2c`: I2C controller at 400 kHz; the target answers on the pins.
- `both`: SPI controller and UART transmitter at the same time, one on each engine, fed through the shared memory. The
  first 60,000 of the 75,002 clocks of the test.

**When inputs change and outputs are read.** Inputs change 3.334 ns after the rising clock edge at the pin, and outputs
are compared 3.334 ns before the next one. These are the numbers in the timing constraints (20% of the period).

## Are the delays really there?

An SDF file that is silently ignored gives a perfect result, so this was checked in four ways.

1. **Every entry is counted.** `prep.py` counts what it reads and what it writes (`counts.json`). For each corner:

   | Entry | Count |
   |---|---|
   | wire delays, each checked against the netlist | 90,312 (28,433 to 30,874 of them are 0 ps) |
   | cell delays | 138,511 |
   | set-up / hold limits | 6,362 / 6,362 |
   | recovery / removal limits (reset) | 2,842 / 2,842 |
   | pulse-width limits | 8,532 |

   The only cells without an entry are 2,941 + 235 tie cells and 131 antenna diodes, which have no delay.
2. **The simulator reports every entry that finds no place**, and `verdict.py` fails the run if there is one. There are
   none. As a cross-check, the simulator's own list of applied entries (`+sdf_verbose`, fast corner) was compared line by
   line with the SDF file that `prep.py` writes: all 225,341 entries were applied. These are 197,949 delays (138,511 for
   cells and 59,438 for wires; wires of 0 ps are not written) and 27,392 limits. Set-up and hold have 6,588 entries
   each there, more than in the table, because `prep.py` writes each limit once for rising and once for falling data.
3. **One path was compared with STA, pin by pin** (`probe.py`, slow corner, the slowest path of flip-flop
   `_55914_`; done on gds run 51632613488, whose netlist is identical and whose delay files differ only in the date).
   STA adds 5% to late paths as a margin; the SDF file does not contain it, so it is divided out here.

   | Pin | STA | Simulation |
   |---|---|---|
   | first clock buffer, input | 224 ps | 224 ps |
   | last clock buffer, output | 1,326 ps | 1,326 ps |
   | `_55914_/CLK` | 1,344 ps | 1,344 ps |
   | `_55914_/Q` | 1,799 ps | 1,799 ps |
   | `wire1557/X`, 5 cells later | 3,098 ps | 3,097 ps |
   | instruction memory 0, clock to output bit 16, rising | 5,298 ps (SDF) | 5,298 ps |
   | the same, falling | 5,161 ps (SDF) | 5,161 ps |

   Beyond `wire1557` the programs never drive the whole slowest path at once, so the simulation is earlier than STA.
   It is never later.
4. **Wrong timing is noticed**, see the next section.

## Does it notice a fault?

Each of these runs has a fault on purpose. All use the `spi` program.

| Corner | Fault | Result |
|---|---|---|
| slow | instruction memory 0 reads 12,000 ps later | 200 mismatches, then stopped; no check fired |
| slow | clock buffer `clkbuf_leaf_187_clk_regs` 3,500 ps later | 200 mismatches, 2 set-up checks fired |
| typical | the same buffer 2,500 ps later | 200 mismatches, no check fired |
| fast | the same buffer 1,500 ps later | 200 mismatches, 1 set-up check fired |
| slow | clock period 10 ns (11 ns is clean) | 200 mismatches, outputs go to X, 1 set-up check fired |
| typical | clock period 6 ns (7 ns is clean) | 200 mismatches, no check fired |
| fast | clock period 4 ns (5 ns is clean) | 156 mismatches, 1 set-up check fired |

- **The output comparison catches more than the checks.** A signal that is late by more than its check window breaks no
  check: the flip-flop just takes the wrong value.
- **A late clock shows up as a set-up violation.** The new data arrives shortly before the late clock edge that should
  still have taken the old data. STA would call it a hold violation.
- **A planted delay within the slack does no harm.** With 8,000 ps on instruction memory 0 the slow corner stays clean.
  A longest-path calculation over the same delay file gives that memory at least 8,016 ps of slack.
- **The short periods are not the speed limit of the chip.** STA, which looks at every path, needs about 15 ns in the
  slow corner. These programs do not use the slowest paths. The outputs are always read 3.334 ns before the next edge,
  so in the typical and fast corners the output delay alone can cause the mismatches. The slow run at 10 ns is the clear
  case: a set-up check inside the chip (`_56748_`) fires first, and the X that follows reaches the outputs.

## Two violations in an earlier attempt

An earlier version of this simulation reported two hold violations in the fast corner. They were a fault of the set-up,
not of the chip.

- **What was wrong.** The limits of the memories had not been annotated. The PDK model then checks against its
  placeholder of 1,000 ps. The wires had no delay either, so data arrived too early.
- **Reproduced.** `placeholder.py` rebuilds these conditions; the job `fast both placeholder-limits` runs them. It reports
  63 hold violations, all on data pins of the two instruction memories. The log of the earlier attempt was not kept, so
  it cannot be proved that its two are the first two here. They are on the same memories, and the times fit: 952 and
  962 ps after the clock then, 942 and 951 ps now.
  Why the earlier attempt reported only two and not 63 is not known.
- **Where and when.** The first two are on `A_DIN[0]`, at the second clock edge of the simulation, during reset. The pins are
  driven by flip-flop `_55112_`, which holds write data and has no reset (`RESET_B` is tied high). At that edge it goes
  from X to 0.
- **Against the real limits there is no violation, not even without wire delays.** The earliest of the 63 data changes
  comes 735 ps after the clock, and the largest real limit of these pins is 334 ps. For the first two:

  | Pin | Data after the clock, no wire delays | Real hold limit | STA slack, all margins included |
  |---|---|---|---|
  | `core.imem0/A_DIN[0]` | 942 ps | 288 ps | +0.498 ns |
  | `core.imem1/A_DIN[0]` | 951 ps | 101 ps | +0.777 ns |

  STA meets hold on all 64 data pins of the two memories. The smallest slack is +0.380 ns, at `core.imem1/A_DIN[2]`
  (`din_hold.tcl`, artifact `sdf-sta`).
- With the real limits and the real wires the same program runs without a violation.

## What prep.py changes, and why

The simulator cannot take the files as they are. Nothing is left out; the entries are only rewritten.

- **Wire delays.** The simulator crashes on SDF `INTERCONNECT` entries. Each wire delay becomes a small cell `lyr_wire`
  in front of the input pin that it belongs to. The script checks that the source named in the entry really drives that
  pin.
- **Set-up and hold.** The combined checks `$setuphold` and `$recrem` become separate ones. The simulator keeps one limit
  for rising and falling data, so both get the stricter of the two.
- **Negative limits become 0**, which is stricter. A negative hold limit means that the data may change a little before
  the clock edge.
- **Memories.** The SDF file has one entry per bit, the PDK model has one check for a whole bus. The model gets one path
  and one check per bit. The storage part of the model is unchanged.

## What this does not cover

- **A violation inside a memory is only reported.** The PDK memory model does not destroy the stored word. A flip-flop
  model does go to X. `verdict.py` therefore fails on any report, whether or not an output differs.
- **Only the paths that these programs use.** STA covers all of them.
- **No 5% margin, no clock jitter, no crosstalk and no voltage drop.** STA has the 5% and 0.25 ns of clock uncertainty;
  voltage drop is in `docs/verification/voltage-drop.md`.
- **Inputs change at one fixed moment in the clock cycle.** A real host is not synchronous to the clock. The input
  synchronisers will then sometimes see a change at the clock edge. That is what they are for, and this simulation does
  not exercise it.
- **The Tiny Tapeout multiplexer and the pads** outside the tile have no delay here.
- **The three nominal corners only**, not mixed ones.

## Running it

    python3 prep.py NETLIST.nl.v CORNER.sdf PDK/libs.ref slow          # add --early for the fast corner
    ./programs.sh vec                                                  # records spi.hex, i2c.hex and both.hex
    CVC=path/to/cvc64 ./run.sh slow vec/spi.hex                        # +T=12000 sets another period, in ps

A run needs about 0.2 GB of memory and simulates 110 to 450 clocks per second. The workflow `sdf` does the
same for a gds run, planted faults included. It starts on a push to branch `sdf-sim`, or by hand once its file is on main.

| File | Purpose |
|---|---|
| `prep.py` | rewrites netlist, delays and cell models for the simulator |
| `programs.sh`, `record.py` | save the pins of the firmware tests |
| `tb.v` | drives the inputs, compares the outputs |
| `run.sh`, `verdict.py` | one run and its verdict |
| `probe.py` | compares arrival times with STA |
| `placeholder.py`, `din_hold.tcl` | explain the two violations of the earlier attempt |
