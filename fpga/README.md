# Lyrebird on an FPGA board

The netlist of the final layout has run on an SQRL Acorn board: [results](../docs/verification/fpga-replay.md), [how it works](replay/README.md).

The rest of this page is a second, smaller build for a board you can buy. **Status: built and simulated, not yet run on a board.**

This folder puts the tape-out top module `tt_um_lyrebird`, unchanged, on a Digilent Cmod A7-35T (Xilinx Artix-7). Only the SRAM macros are replaced, by block RAM with the same ports ([`sram_bram.sv`](sram_bram.sv)). A small bridge turns the board's USB serial port into the chip's SPI host interface, so one USB cable is enough to load and run firmware.

| | |
|---|---|
| Tools | openXC7: Yosys, nextpnr-xilinx, prjxray. No vendor tools |
| Size | 12,866 of 20,800 LUTs, 2,750 flip-flops, 3 block RAMs |
| Clock | 40 MHz. The best of four placements reaches 42.2 MHz. The chip itself is signed off at 60 MHz |
| CI | [`fpga-cmod.yaml`](../.github/workflows/fpga-cmod.yaml) builds the bitstream and runs the self-test in simulation |

At 40 MHz all firmware must be assembled for `FCLK=40000000`.

## Use

1. Download the bitstream from the latest `fpga-cmod` run, or build it with `bash fpga/build.sh`.
2. Load it: `openFPGALoader -b cmoda7_35t cmod_a7.bit`.
3. Run `python fpga/board.py COM5` with the name of the board's serial port (needs `pyserial`). It tests the data memory, both program memories and both engines.
4. For your own programs, use `BoardHost` from [`board.py`](board.py). It has the calls of the simulated host (`load_program`, `configure`, `start`, `tx_push`, `rx_pop`).

The pin assignment is in [`cmod_a7.xdc`](cmod_a7.xdc). The pins are 3.3 V only: never connect USB VBUS or any 5 V signal.

`bash fpga/sim/run.sh` runs the same self-test on the RTL behind the bridge, with the PC's bit rate exact and off by 1% either way.
