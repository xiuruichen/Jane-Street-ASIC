# Lyrebird on one page

Lyrebird is a chip that speaks serial protocols as firmware. Two small engines run programs with exact timing, like the PIO blocks of a Raspberry Pi Pico. The difference: line coding, CRC, clock recovery and packet matching are programmable hardware that no protocol owns.

![Two unbroken sine waves from one engine above five reloads of the other](writeup/img/live-reload.svg)

**Change one protocol while another runs.** One engine plays 48 kHz sound. The host loads FlexRay, Ethernet, WS2812, DMX512 and USB Power Delivery into the other engine, one after the next. No edge of the sound moves by even one clock. [Try it in your browser](https://xiuruichen.github.io/Jane-Street-ASIC/live.html).

**Short programs.** To send a 32-bit word in Manchester code, Raspberry Pi's PIO program executes 128 instructions. Ours executes 5, and the CRC is computed on the way. (The complete Ethernet transmitter is 57 instructions long.) The same hardware, set up differently, serves USB, HDLC and FlexRay.

**Protocols it was not designed for.** After the design was fixed, we tried 16 more protocols. A public random draw picked 8. The other 8 are every remaining protocol in the same catalogue whose signalling was new to us and fits the pins. One AI agent wrote hidden tests, and another wrote the programs without seeing them. 15 of 16 passed on the first try, with no hardware change. The 16th failed because of a fault in its test; we count it as a miss. [Results](process/blind-round/results.md).

**Protocols invented for the test.** Separate sessions of the same AI model then made up 50 protocols, and a public random draw picked 32. The author, again without the tests, scored 23 of 32. One fault in our test bench caused all nine fails. We corrected it after seeing the scores; then all 32 pass with the same firmware, also on the gates of the layout. [Results and limits](process/invented-round/results.md).

| | |
|---|---|
| Firmware | 120 programs in 74 families (69 protocols, 5 signal utilities); an outside decoder or library takes part in checking 97, and 23 have only a reference written here ([matrix](protocols.md)) |
| Real signals | 31 public recordings of real devices, played into the pins ([results, including lost frames](verification/real-captures.md)) |
| Proofs, for every program | an instruction takes one tick plus its written delay unless it stalls; one engine cannot disturb the other, under four stated rules and if no program runs into memory that was never loaded ([proofs](verification/formal.md)) |
| Synthesis and layout | a solver proves that the logic of the final netlist equals the RTL, for any input and any number of clocks after reset ([proof](../formal/lec/README.md)) |
| The finished layout | its gates match the model on every pin for 672 million clocks, with all 127 program files ([replay](verification/gate-level.md)). With the extracted delays switched on, three programs run without an error at 60 MHz in all three corners ([delay simulation](../test/sdf/README.md)) |
| Real hardware | the final netlist ran on an FPGA at 40 MHz: the recorded firmware runs, which cover the same 672 million clocks, match on every pin, then 4.3 MB read from a real SPI flash memory without a wrong byte ([FPGA results](verification/fpga-replay.md)) |
| Physical design | 60 MHz with 1.574 ns to spare at the slow corner, no routing, antenna or LVS errors, Tiny Tapeout precheck passes ([run](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51655282802)) |

**Not shown:** there is no silicon yet. The FPGA run shows the logic, not the 60 MHz timing, and the SPI flash is the only live device so far. Full-speed USB is not implemented. [All limitations](writeup/lyrebird.md#8-known-limitations).

**Next:** the [write-up](writeup/lyrebird.md), or [run a program in the browser](https://xiuruichen.github.io/Jane-Street-ASIC/playground.html).
