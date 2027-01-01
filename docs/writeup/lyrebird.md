# Lyrebird: protocols as firmware, with the hard parts in hardware

Entry to the Jane Street protocol-emulator ASIC competition. IHP SG13 CMOS5L through Tiny Tapeout, 8x4 tiles, 60 MHz.
[One-page summary](../summary.md) · [Repository](https://github.com/xiuruichen/Jane-Street-ASIC) · [Try it in the browser](https://xiuruichen.github.io/Jane-Street-ASIC/playground.html) · [Film (1 min)](https://xiuruichen.github.io/Jane-Street-ASIC/lyrebird.mp4)

Lyrebird is a chip with two small engines that run protocol programs with exact timing, like the PIO blocks of a Raspberry Pi Pico. Line coding, CRC, clock recovery and packet matching are programmable hardware that no protocol owns. We have written 120 programs for it, in 74 families: 69 protocols and 5 signal utilities. They run on a clock-exact model of the chip and on the gates of its finished layout, in simulation and on an FPGA; there is no silicon yet.

## 1. Change one protocol while another runs

**You can give this chip a new protocol while it is busy with another one, and no edge that the running one sends moves by even one clock.**

![Two unbroken sine waves from engine 0 above five reloads of engine 1, with the waveform of each protocol it then sends](img/live-reload.svg)

In this run engine 0 plays 48 kHz stereo sound. Over the chip's SPI port, the host stops engine 1, gives it a new program and starts it again, five times:

| Engine 1 becomes | Program size | What it asks of the shared hardware | Reload time |
|---|---|---|---|
| FlexRay, 10 Mb/s | 40 instructions | plain bits, 24-bit frame CRC | 0.64 ms |
| 10BASE-T Ethernet | 57 instructions | Manchester code on a pair of opposite wires, CRC-32 | 0.72 ms |
| WS2812 pixels | 4 instructions | a clock divider with a fractional part | 0.49 ms |
| DMX512 lighting | 20 instructions | plain bits, then a break | 0.56 ms |
| USB Power Delivery | 139 instructions | biphase mark code, made with the NRZI coder at twice the bit rate; the host supplies the CRC | 1.07 ms |

The five reloads take 3.5 ms. The whole run takes 10 ms, because engine 1 also transmits after each reload and the host keeps the sound queue filled.

We compared every edge of the sound with a run in which engine 1 is never touched. They are equal, clock for clock. The [test](../../sw/tests/test_fw_live_swap.py) gives this result on the Python model of the chip, on the chip's source code (the RTL) and on the logic gates of the finished layout ([gate run](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51749356591)). sigrok, an open-source logic analyser program, decodes FlexRay, WS2812, DMX512 and USB Power Delivery. A frame reader of our own decodes Ethernet.

**[Try it in your browser](https://xiuruichen.github.io/Jane-Street-ASIC/live.html)**: load the five in any order, or starve the sound queue and watch the comparison fail.

## 2. Protocols it was not designed for

A flexible chip should handle a protocol that arrives after the hardware is finished, that nobody picked because it is easy, and that is judged by a test the programmer cannot see. We ran that experiment 16 times.

A public random beacon picked 8 device protocols from sigrok's catalogue. The other 8 are every remaining protocol there whose signalling was new to us and fits the pins. One AI agent wrote a test for each, and we published the hashes of the tests. A second agent wrote the programs from the chip's manual and a one-page request per protocol. It never saw a test or a verdict, and we searched its command log to check that.

| Signalling new to us | Instructions | Device picked at random | Instructions |
|---|---|---|---|
| AC'97 audio controller | 26 + 46 | Arm TPIU trace port | 8 |
| AUD processor trace (Renesas) | 13 + 8 | MIPS EJTAG debug port | 9 |
| DSI lighting (Tridonic) | 11 | STM32 JTAG, two devices in a chain | 9 |
| EM4305 RFID writer | 34 | MRF24J40 radio | 14 |
| Morse | 9 | RFM12 radio | 14 |
| SDA 2506 EEPROM | 36 | PCA9571 port expander, 1 MHz I2C | 24 |
| Seven-segment display | 9 | DS2408 port expander, 1-Wire | 33 |
| ST7735 display | 14 | DS2433 EEPROM, 1-Wire | 33 |

*"26 + 46" means one program on each engine. The left half is the harder one: on the right, the chip runs the bus and much of the command set is Python code on the host.*

- **15 of 16 passed on the first try**, with no change to the hardware, the assembler or the model. All 16 programs were written in 35 minutes.
- **EM4305 failed.** The fault was in its test, which also rejects its own correct waveform after a slightly longer pause. The same program, unchanged, passes the corrected test. We found this after seeing the result, so we still count it as a miss.
- **All 16 runs match on the gates** of the finished layout, on every pin and every clock.

Both agents are the same AI model, so they could share a misreading. sigrok's decoders are the independent check. [Results, tests, programs and the audit of the author](../process/blind-round/results.md) are public, and one CI workflow repeats the round.

### 32 protocols invented for the test

A model may know real protocols from its training. So we asked other AI sessions, which did not know the chip, to invent 50 new ones, each with a description, a hidden test and a reference device. Public randomness drew 32 of them. In 22 of the 32 the two sides answer each other, and in 13 of these the peer starts and the chip must reply in time.

- **First score: 23 of 32.** The author had the descriptions, the chip's manual, the assembler and the model, but not the tests.
- **All nine fails had one cause, a fault in our bench.** It gave the memory of the model and the memory of the RTL different random contents at power-up, and then required equal pins when a word was read that nobody had written.
- **With equal contents, all 32 submissions pass, with the same firmware**, on the RTL and on the gates of the finished layout. We made this correction after seeing the scores, so we report both numbers.

Inventor, tester and author are the same AI model, and we ran the round ourselves. [Results, limits and all files](../process/invented-round/results.md).

### The other programs

| Group | Examples |
|---|---|
| Packet networks | low-speed USB, 10BASE-T transmit and receive, CAN, FlexRay, HDLC, LIN |
| Board buses | UART, SPI and I2C (both sides), 1-Wire, I2S, MDIO, SMBus, LPC |
| Debug ports | JTAG, SWD, AVR PDI, STM8 SWIM |
| Lighting, motors, sensors | WS2812, DMX512, DALI, DShot600, SENT, BiSS-C, SSI |
| Radio and infrared | RC-5, RC-6, NEC, Sony SIRC, EM4100, DCF77, Oregon Scientific |

The [protocol matrix](../protocols.md) lists each program with its size, rates, check and limits. To write one yourself, start from the [example](../../examples/new-protocol/README.md): edit the program, and for some changes the matching constants of its receiver, then run one command. The [playground](https://xiuruichen.github.io/Jane-Street-ASIC/playground.html) runs programs on the model in your browser.

## 3. Why the programs are short

A protocol on Lyrebird is a short program plus a few settings. The program for [WS2812 LED strips](../../sw/firmware/ws2812_tx.pasm) has four instructions. Its settings choose the pin, the length of a tick and 24 bits per LED:

```
bitloop:
    out x, 1        side 0 [3]      ; pin low for 4 ticks, take the next bit
    jmp !x do_zero  side 1 [2]      ; pin high for 3 ticks, branch on the bit
    jmp bitloop     side 1 [2]      ; a 1: stay high for 3 more ticks
do_zero:
    nop             side 0 [2]      ; a 0: go low for 3 ticks
```

`side` sets the pin in the same clock as the instruction, and `[n]` adds n ticks. With a tick of 125 ns, a 0 is 375 ns high and 875 ns low, and a 1 is 750 ns high and 500 ns low. The LED tells them apart by that difference alone. This style comes from the PIO blocks of Raspberry Pi's chips. Faster protocols need more than PIO offers, and that is where Lyrebird differs.

Raspberry Pi publishes a [PIO program](https://github.com/raspberrypi/pico-examples/blob/master/pio/manchester_encoding/manchester_encoding.pio) that sends 10 Mb/s Manchester code, in which every bit is two opposite half-bits. It handles each bit in software: fetch it, branch on it, drive one half, drive the other half. That is **4 instructions per bit, or 128 for a 32-bit word**.

This is the inner loop of our [10BASE-T transmitter](../../sw/firmware/ethernet_tx.pasm):

```
word_loop:
    pull block          ; next 32-bit word from the host
    out line, 32        ; Manchester-coded, on both wires, and added to the CRC-32
    sub x, 1
    jmp !x last_word
    jmp word_loop
```

That is **5 instructions for the same 32 bits**, with the frame's CRC computed on the way. At 60 MHz a 10 Mb/s bit lasts 6 clocks, so the word takes 192 clocks on the wire. The engine is busy for 15 of them, 5 instructions of 3 clocks each. The rest of the 57 instructions send the preamble, the CRC, the end-of-frame pulse, the gap between frames and the idle pulses that an Ethernet port expects.

Nothing in the chip belongs to Ethernet. `out line` goes through a line coder that the program has set to "Manchester, two wires", and past a CRC unit that the host has loaded with the Ethernet polynomial. Set the same two units to USB's line code (NRZI: a 0 toggles the line, a 1 keeps it), to an extra bit after six ones, and to USB's CRC-5 and CRC-16. The engine then sends and receives low-speed USB packets.

## 4. Architecture

![Lyrebird block diagram](img/architecture.svg)

**Engines.** Each engine has its own 256-word program memory, two registers, two shift registers, a 16-bit timer and small input and output queues. An instruction is 32 bits wide and takes one *tick* plus the delay written in it. A tick is one period of the engine's clock divider, 2 chip clocks or more, so an engine runs up to 30 million instructions per second. There are 17 opcodes. Eight shared flags let the engines signal each other and interrupt the host.

**What PIO does not have:**

| Unit | What the program can set | Used by |
|---|---|---|
| Line coder, both directions | plain, NRZI or Manchester; inversion; an extra bit after N ones; two opposite wires | USB, Ethernet, HDLC |
| CRC unit, two banks | width (up to 32 bits in one bank, 16 in the other), polynomial, start value, bit order, final XOR, check of the received CRC | USB uses both banks in one packet |
| Clock recovery | the divider re-centres the sampling point on every input edge | Ethernet and USB receive, UART |
| `WAIT ... timeout` | a wait that branches away when time runs out | every protocol with an unreliable peer |
| `MATCH`, `JTAB` | compare the newest 16 received bits under a mask; jump through a table | start-of-frame marks, packet types |
| Line force | a line state that queues *behind* the data still being sent | end of a USB packet or Ethernet frame |

The line force shows how we kept protocols out of the hardware. USB ends a packet by holding both wires low, and an early version had a bit for exactly that. A review called it a USB feature in disguise. We replaced it with "after the queued data, hold any state for as long as the program says", and Ethernet then used it unchanged.

**Memory.** The engines and the host share a 512-word data memory in a fixed order: engine 0, engine 1, host, repeat. An engine gets its turn whether or not the others use theirs. Queues in this memory, called *rings*, refill the small queues of an engine without the host. One engine's output ring can feed the other engine.

**Host and pins.** Any microcontroller with SPI can load programs, start both engines on the same clock and stream data ([`docs/host.md`](../host.md)). The chip has 24 signal pins: 16 carry protocols, 4 are the SPI port, 1 is an interrupt and 3 are reserved.

### Compared with PIO

| | RP2040 / RP2350 PIO | Lyrebird |
|---|---|---|
| Engines | 8 / 12 | 2 |
| Program memory | 32 instructions, shared by 4 engines | 256 instructions per engine, private: this makes the reload in section 1 possible |
| Manchester, NRZI, extra bits | in program code | programmable hardware, both directions |
| CRC | none in PIO; the DMA engine offers two polynomials | hardware, any polynomial |
| Clock recovery | in program code | hardware |

PIO has more engines and a faster clock. The [full comparison](comparison.md) includes the TI PRU, which is a far better general-purpose processor.

## 5. One engine cannot disturb the other

**This is proven on the RTL, not only tested.** Load any program into one engine: the protocol pins of the other, the *running* engine, do not change on any clock. A solver checked this for every possible program, with no limit on run length. The proof puts two copies of the complete chip side by side, each with both engines, the memories and the SPI port. The host sends both copies the same SPI frames at the same time. Only the data for the other engine, the *loaded* one, may differ between them, in every bit. That engine's program memory may return anything. The solver shows that the running engine's state, queues, memory and pins stay equal in the two copies ([theorem and assumptions](../verification/formal.md#isolation-between-the-engines)).

There are four rules, one for each deliberate way in which engines can talk to each other:

1. The running engine's program does not use the shared flags.
2. Neither engine drives a pin that the other one drives or reads.
3. Their rings do not overlap in memory, and neither feeds the other.
4. The host does not pop received data straight from the loaded engine's queue. If it pushes data to that engine, the engine's output ring is on in both copies or off in both.

We removed each rule in turn, and the proof failed each time. The proof also assumes that a program never runs into memory that the host has not loaded.

A second proof covers timing: for every program, an instruction finishes exactly one tick plus its delay after the one before it. If it has to wait for data or a pin, it changes nothing meanwhile and keeps its delay.

To test the proofs, we planted 46 bugs in the RTL, and each one makes a proof fail. One is a memory order that skips a turn nobody needs. That is a tempting optimisation, and it would break the isolation.

Reloading has one trap. A restart clears the program counter and the queues, but not the registers, the line settings or the pin levels. The host therefore first runs a short clean-up program on the stopped engine ([how to reload](../host.md#reloading-one-engine-while-the-other-runs)).

## 6. How we know it works

AI tools wrote both the Python model and the RTL. If the two agree, both can still be wrong. So we ask two questions: is the model right, and does the chip equal the model?

| Question | Method | Result |
|---|---|---|
| Is the model right? | Outside tools read the waveforms: sigrok, scapy, tshark, CRC libraries | they take part in checking 97 of the 120 programs; 23 have only a reference written here ([list](../protocols.md)) |
| Does the RTL equal the model? | Random programs and random host traffic run on both, compared on every clock | equal; 179 of 206 state elements are compared directly, the rest through the pins ([run](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51894636271)) |
| Do the gates equal the RTL? | A solver compares the final netlist with the RTL | proven: 9,037 of 9,037 checks, by two solvers ([run](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51752125025)) |
| Do the gates equal the model? | The firmware tests, replayed on the finished layout | equal for 672 million clocks |
| Does it run in real hardware? | The same netlist on an Artix-7 FPGA at 40 MHz: the recorded firmware runs (they cover the same 672 million clocks), then a real flash memory chip on the pins | no pin differs; 4.3 MB read from the flash, no byte wrong ([FPGA](../verification/fpga-replay.md)) |
| Would we notice a bug? | Change the RTL in thousands of small ways; a test must fail each time | 3,229 of 3,474 changes caught; the other 245 are classified as having no effect, 8 of them under a rule that no proof enforces yet. In the engine's control logic we planted 22 bugs by hand instead, and all were caught ([details](../verification/mutations.md#generated-campaigns-in-total)) |

**Random traffic on the whole chip.** The programs above are orderly. So we also sent random programs, random commands and broken-off SPI frames to the chip's pins, for 2.28 billion clocks. In 1.46 billion of them we compared every output pin with the model, and none differed. All 112,874 words sent to programs that echo them came back once, in order. In 4,000 pairs of runs, only the data for engine 0 differed, and engine 1 never showed it. Of 22 planted faults, 20 were caught. We expect the other two to be invisible at the pins, but have not proved that ([method and limits](../../test/chip_random/README.md), [run](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51749510123)).

**The final netlist is proven equal to the RTL.** Synthesis and layout turn the RTL into about 93,000 cells, and any of those steps could go wrong. A solver compares the two ends directly, without simulation. After three clocks of reset, every output, every register that the chip uses and every memory input is the same on every clock, for any input and any length of time. We then planted 11 faults in the netlist, such as one wrong gate or two swapped wires. Each one broke the proof at the place we changed, with a concrete example of the difference.

Our RTL leaves a few values undefined, and synthesis may choose any value there. A second version of the proof shows that the choice never matters if the host follows the register rules. The proof is about logic only: timing, the inside of the memories and the step from netlist to layout have their own checks ([method and assumptions](../../formal/lec/README.md)).

**The firmware tests also run on the gates.** They touch the model only through its 24 pins. We record those pins on every clock and play the inputs into the gate-level netlist, which starts with random memory contents. If sigrok accepts a waveform as USB and the gates produce the identical waveform, the gates send valid USB. The first complete replay also found a weak test: it had set the model to 4-word FIFOs, while the chip has 2-word FIFOs, so the model accepted a byte that the chip drops. The test now uses the chip's depth.

All 127 program files ran (the 120 counted programs and 7 that repeat or support one). On every pin and every clock, the gates equal the model ([method and results](../verification/gate-level.md)).

That replay has no gate delays. SPI, I2C, and SPI beside UART also run with the delays extracted from the layout, in the slow, typical and fast corners, without an error ([delay simulation](../../test/sdf/README.md)).

**Timing is known before a program runs.** A tool reads the assembled program, follows every path and prints the shortest time between any two pin events, and the longest where one exists. A program can state its requirement in one line, for example `pin 14 from bit to bit = 1 us`, and the tool answers `PASS` or `FAIL`. We checked the tool against our own test suite: 1.2 million recorded gaps, none outside its bounds. If the host always delivers in time, 44 of our programs have one fixed length for every gap, and 27 more have a known maximum. The tool is tested, not proved ([method and table](../verification/pin-timing.md), [run](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51894359053)).

**Real devices.** A test that generates its own input can share a mistake with the program. So we also play 31 public recordings of real devices into the pins: RFID cards, remote controls, a PC keyboard, lighting controllers and the CAN bus of a boat. For all 15 RFID cards, our chip reads the same number as the commercial reader that was recorded with the card ([all results, including lost frames](../verification/real-captures.md)).

**What this found.** Three examples ([more](../verification/findings.md)):

- *A bug in the specification.* The clock-recovery rule sampled one clock off centre at odd divider settings. The specification, the model and the RTL all agreed, and all were wrong. A sweep of the sender's clock error found it: Ethernet reception failed with a sender clock only 0.01 % off. It now works from 15 % slow to 15 % fast.
- *Bugs that only real devices showed.* Our RFID reader passed every generated test and read nothing from the recordings, because we had assumed the wrong polarity. Our keyboard receiver lost 10 of 18 bytes, because it took a busy PC for a broken keyboard. Both needed only a change of program.
- *Programs that worked by accident.* Two programs jumped past their last instruction, to memory that nobody had written. In the model that memory was zero, which means "jump to 0". On the gates it is random, and a motor driver's direction pin was wrong. The assembler now rejects such a jump.

## 7. Physical design

The build we submit is tagged `v6-closes`. [`flow-changes.md`](../flow-changes.md) lists what we changed in the Tiny Tapeout flow.

| `v6-closes`, [run 51655282802](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51655282802) | |
|---|---|
| Setup time to spare at 60 MHz: slow / typical / fast corner | +1.574 / +6.930 / +10.041 ns |
| Hold time to spare: slow / typical / fast corner | +0.817 / +0.500 / +0.234 ns |
| Routing violations, antenna violations, LVS errors | 0, 0, 0 |
| Tiny Tapeout precheck and gate-level test | pass |
| Voltage drop at the worst cell: default activity / every signal toggling | 15 / 66 mV; the slow corner allows for 120 mV |
| Logic cells / SRAM / core area | 0.605 / 0.179 / 1.208 mm²; logic and SRAM fill 65 % of the core |
| Power at 60 MHz, typical corner | 16 mW |

The units that PIO does not have take 0.070 mm² of the engines' 0.276 mm² after synthesis, a quarter.

**Routing set the size, not area.** Only one metal layer carries horizontal signals. In an early floorplan, three engines filled 63 % of the free area and could not be routed, so the chip has two.

**The process files leave out about half of the wire load.** The technology file has no coupling between neighbouring wires. The timing repair tool therefore stopped at an estimate of +0.82 ns, and the final extraction of the same netlist gave -3.63 ns. We fitted the wire capacitance to 23,013 extracted nets and put the values into the configuration. The tool then saw the problem and repaired it. Any dense design on this process can use the same few lines ([values](../research/rc-correlation.md)).

**The result can be rebuilt.** Two runs of the flow gave the same netlist, byte for byte, and layouts that differ only in date stamps. More lessons and every step of closing the timing are in [`timing-history.md`](timing-history.md).

## 8. Known limitations

- **No silicon yet.** The final netlist ran on an [FPGA](../verification/fpga-replay.md), which shows its logic in real hardware but not its timing: the FPGA runs at 40 MHz and uses its own memory blocks. The 60 MHz come from static timing analysis. The [bring-up steps](../info.md#how-to-test) are written.
- **One live device.** The chip on the FPGA has talked to one real part, an SPI flash memory. All other protocols are tested in simulation and with recordings. Ethernet and USB are checked as digital signals, without voltage levels or pulse shapes, and need an external transceiver. The recordings cover listening only.
- **Isolation holds under the four rules in section 5**, and only if a program never jumps to words that the host has not loaded. The isolation proof reads the RTL; the proof that the netlist equals the RTL carries it over to the gates, but neither covers analogue effects. The engines share one SPI port, so a long load for one delays the next data for the other.
- **The gate-level replay covers the waveforms we ran.** Only three programs ran with gate delays; every other path relies on static timing analysis.
- **Electrical margins.** 112 pins exceed the slew limit in the slow corner, and 3 each in the typical and fast corners. One memory output exceeds its capacitance limit by 2 % in the fast corner. Setup and hold are met. The voltage drop comes from average currents and does not cover short dips.
- **Waived flow checks.** The flow reports 318 power-grid violations and 140 overlaps, all at the power pins of the SRAM macros, and we set both checks not to stop the build. Our own geometry check covers these places, and LVS is clean. Magic DRC is off; the KLayout rule check in the Tiny Tapeout precheck runs instead ([details](../flow-changes.md)).
- **Not everything fits.** Full-speed USB (12 Mb/s) is not implemented. CAN reception removes its extra bits in program code. FlexRay is a frame transmitter only, checked against sigrok's decoder and not against the specification text. The [protocol matrix](../protocols.md) lists the limits of every program.

## 9. How AI was used

AI tools wrote the code, tests and documents: mostly Claude Code (Claude Opus and Claude Sonnet models), with OpenAI Codex and OpenCode with a DeepSeek model for review and audit. A human set the goals, decided the scope and approved the milestones. The agent that wrote a part did not review it, and outside tools had the last word wherever they exist. [Tools and controls](../process/ai-tools.md), the unedited [review scores](../process/judge-log.md) and the [notebook](notebook.md) are public.
