<!---

This file is used to generate your project datasheet. Please fill in the information below and delete any unused
sections.

You can also include images in this folder and reference them in the markdown. Each image must be less than
512 kb in size, and the combined size of all images must be less than 1 MB.
-->

## How it works

Lyrebird speaks serial protocols from small programs. A microcontroller loads a program over SPI, and the chip then drives and samples its pins to the exact clock. The microcontroller only moves the data, through FIFOs or the on-chip memory.

The chip has two independent engines. Each engine has its own 256-word instruction memory, two shift registers, two counters, a timer and FIFOs. An instruction takes one tick plus a delay written in the instruction, so you can read the timing of a program from its text.

Each engine also has hardware that other programmable I/O blocks leave to software:

- a line coder for NRZ, NRZI and Manchester, with bit stuffing and differential outputs
- a CRC unit for any polynomial up to 32 bits, with two banks
- a clock divider that re-centres its sampling point on input edges
- waits with a timeout, masked compare and jump tables

None of this hardware belongs to one protocol. The repository has more than 100 tested programs, among them UART, SPI, I2C, 1-Wire, low-speed USB, 10BASE-T Ethernet, CAN, JTAG, SWD, DMX512 and WS2812.

The engines share a 512-word data memory on a fixed rota: every engine has its own time slots, so one engine cannot delay the memory access of the other.

Documentation: the write-up (`docs/writeup/lyrebird.md`), the instruction set (`docs/isa.md`), the host interface (`docs/host.md`) and the assembler (`docs/pasm.md`) are in the project repository. A browser playground runs the programs on the chip model: https://xiuruichen.github.io/Jane-Street-ASIC/playground.html

### Pins

| Pins | Function |
| ---- | -------- |
| `ui_in[7]`, `ui_in[6]`, `ui_in[5]`, `uo_out[7]` | SPI host: SCK, CS_n, MOSI, MISO (mode 0) |
| `uio[0]` to `uio[7]` | protocol pins P0 to P7, bidirectional |
| `ui_in[0]` to `ui_in[4]` | protocol pins P8 to P12, inputs |
| `uo_out[3]` to `uo_out[5]` | protocol pins P13 to P15, outputs |
| `uo_out[6]` | interrupt to the host |
| `uo_out[0]` to `uo_out[2]` | always 0 |

## How to test

1. Set the clock to 60 MHz and reset the design.
2. Connect a microcontroller to the SPI host pins. SCK must be at most a quarter of the chip clock; 10 MHz or less is recommended.
3. Read register `0x0000` with the bytes `02 00 00 00`, then clock in four more bytes. The chip answers `50 4C 59 47` ("PLYG"). This confirms the wiring.
4. Assemble a program, for example the UART transmitter: `python -m lyrebird.asm sw/firmware/uart_tx_line.pasm -D BAUD=115200 -o uart_tx.json`.
5. Load the program and its configuration, start engine 0 and send bytes to its transmit FIFO. The Python host driver `sw/lyrebird/host.py` shows each SPI transfer.
6. The bytes appear at 115200 baud on `uo_out[4]` (P14). Connect a USB serial adapter or a logic analyser there.

## External hardware

A microcontroller with SPI, such as the RP2350 on the Tiny Tapeout demo board. Each protocol also needs its usual electrical parts: pull-up resistors for I2C and 1-Wire, a transceiver for CAN, RS-485 or USB, and a line driver with magnetics for Ethernet. The pins are not 5 V tolerant.
