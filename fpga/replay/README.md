# The final netlist on an FPGA

The gate-level netlist of the accepted layout (tag `v6-closes`) is synthesised again for an Artix-7 200T. Recorded pin
traces of the firmware tests drive its inputs, and a checksum over every output pin on every clock is compared with the
golden model. The FPGA does the work of `test/gl` in real hardware and in real time.

What is the same as on the chip: every gate and flop of the netlist by its function, as the PDK's liberty file describes
it. What is not: the three SRAM macros are block RAM, the gates become lookup tables, and the delays are those of the
FPGA. So this tests the logic, not the timing of the chip. Timing is covered by the sign-off and by `test/sdf`.

## How it works

1. **Record.** `gl-firmware` runs every firmware test, replays each chip run on the gate-level simulator, and keeps what
   the simulator accepted. `record.cpp` turns a run into 32-bit words, "hold these inputs for n clocks", and puts the
   CRC-64 of the expected outputs, the CRC-32 of the words and the number of clocks into the file name.
2. **Build.** `fpga-replay` checks the SHA-256 of the netlist and makes the bitstream with the open openXC7 tools.
   `build.sh` fails if the clock target is missed.
3. **Play.** `board_replay.py` sends the words over a 2.5 Mbaud UART into a 512 KB FIFO. `replay_core.sv` begins a run
   when all of it has arrived, or when the FIFO is three quarters full. If the link falls behind, the clock of the chip
   and the player stops together, so the chip cannot notice. Each reply says whether that happened.
4. **Join.** `report.py` matches the board's results with the test reports. It fails if one chip run is missing, if a repeat of a trace disagrees, or if a rejected trace is not a known planted fault.

## Why a match means something

- The reply carries the CRC-32 of the words that arrived. A bad link is reported as `LINK`, never as a chip fault.
- The checksum is a CRC-64 over 24 output pins per clock. Any single wrong clock changes it with certainty, and any
  other difference goes unnoticed with a chance of about 1 in 2^64.
- The test suite plants faults in some expected traces. Those traces must differ on the board too.
- `sim.sh` runs the real host script against the simulated harness: matching runs, runs larger than the FIFO, a wrong
  signature, a different program and a damaged word.

## Files

| File | Content |
|---|---|
| `replay_core.sv` | UART, FIFO, player, checksum, and the chip's netlist as `tt_um_lyrebird` |
| `acorn_top.sv`, `acorn.xdc`, `build.sh` | SQRL Acorn CLE-215+ (XC7A200T) wrapper, pins and build |
| `record.cpp`, `report.py` | recorder and final report |
| `board_replay.py` | host script, standard library only |
| `sim_top.cpp`, `test_replay.py` | simulation of the whole path |
| `acorn_live.sv`, `acorn_live.xdc` | the same netlist without the player: serial host bridge, engine pins on the board's flash memory |
| `flash_read.py`, `test_flash_read.py` | the chip reads that flash memory over SPI; test against the golden model |
| `sim.sh` | runs both simulations |
