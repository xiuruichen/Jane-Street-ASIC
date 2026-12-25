# Lyrebird: protocols as firmware, with the hard parts in hardware

Entry to the Jane Street protocol-emulator ASIC competition. IHP SG13 CMOS5L through Tiny Tapeout, 8x4 tiles, 60 MHz.
[One-page summary](../summary.md) · [Repository](https://github.com/xiuruichen/Jane-Street-ASIC) · [Try it in the browser](https://xiuruichen.github.io/Jane-Street-ASIC/playground.html) · [Film (1 min)](https://xiuruichen.github.io/Jane-Street-ASIC/lyrebird.mp4)

## 1. The idea in one picture

**You can give this chip a new protocol while it is busy with another one, and the running one does not notice: no edge moves by even one clock.**

![Two unbroken sine waves from engine 0 above five reloads of engine 1, with the waveform of each protocol it then sends](img/live-reload.svg)

The chip has two engines. In this run engine 0 plays 48 kHz stereo sound. Over the chip's SPI port, the host stops engine 1, gives it a new program and starts it again, five times. The whole run takes 10 ms, reloads and transmissions together. Each time engine 1 becomes a different transmitter:

| Engine 1 becomes | Program size | What it asks of the shared hardware | Reload time |
|---|---|---|---|
| FlexRay, 10 Mb/s | 40 instructions | plain bits, 24-bit frame CRC | 0.64 ms |
| 10BASE-T Ethernet | 57 instructions | Manchester code, differential pair, CRC-32 | 0.72 ms |
| WS2812 pixels | 4 instructions | fractional clock divider | 0.49 ms |
| DMX512 lighting | 20 instructions | plain bits, a break queued behind the data | 0.56 ms |
| USB Power Delivery | 139 instructions | NRZI at twice the bit rate, which produces USB PD's biphase mark code; the host supplies the CRC | 1.07 ms |

We compared every edge of the sound with a run in which engine 1 is never touched. They are the same, clock for clock. The [test](../../sw/tests/test_fw_live_swap.py) gives this result on the model, on the RTL and on the gates of the finished layout ([gate run](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51680790637)). sigrok, an open-source logic analyser program, reads back FlexRay, WS2812, DMX512 and USB Power Delivery. A frame reader of our own reads Ethernet. **[Try it in your browser](https://xiuruichen.github.io/Jane-Street-ASIC/live.html)**: load the five in any order, or starve the sound queue and watch the comparison fail.

Two things make this possible. Neither engine can take time, memory or pins from the other, as long as the programs and the host keep to four rules (section 4). And a protocol is a short program, because the hard parts are hardware.

### Why the programs are short

A Raspberry Pi PIO state machine can send 10 Mb/s Manchester code. Raspberry Pi publishes [the program](https://github.com/raspberrypi/pico-examples/blob/master/pio/manchester_encoding/manchester_encoding.pio) (`manchester_tx`). It handles every bit in software: fetch a bit, branch on it, drive one half, drive the other half. That is **4 instructions per bit, or 128 for a 32-bit word**.

This is the inner loop of our 10BASE-T transmitter ([`ethernet_tx.pasm`](../../sw/firmware/ethernet_tx.pasm)):

```
word_loop:
    pull block          ; next 32-bit word from the host
    out line, 32        ; Manchester-coded, differential, and added to the CRC-32
    sub x, 1
    jmp !x last_word
    jmp word_loop
```

That is **5 instructions for the same 32 bits**, and the frame check sequence is computed on the way through. Those 32 bits take 192 clocks on the wire, and the engine works for only 15 of the 192. The other 52 instructions of the program send the preamble, the FCS, the end-of-frame pulse, the interframe gap and the idle link pulses that a real Ethernet port expects.

Nothing in the chip belongs to Ethernet. `out line` goes through a line coder that the program has set to "Manchester, differential", and past a CRC unit that the host has loaded with the Ethernet polynomial. Set the same two units to "NRZI, stuff after six ones" and to USB's CRC-5 and CRC-16, and the engine sends and receives low-speed USB packets. That is the whole design:

> **Lyrebird is a small array of timing-exact engines, like PIO, in which line coding, CRC, clock recovery and packet matching are programmable hardware that no protocol owns.**

The result is 102 firmware programs in 60 protocol families on one fixed chip. That chip closes timing at 60 MHz at the slow corner, passes the Tiny Tapeout precheck, and runs the firmware on its own gate-level netlist.

## 2. Five things we would like you to take away

1. **Generic line machinery beats protocol blocks.** One coder, one CRC unit with two banks and one resynchronising divider cover USB, Ethernet, CAN transmit, HDLC, FlexRay and others (section 3).
2. **You can read the timing off the program.** An instruction takes one tick plus its `delay` field, and a stall never uses up the delay. This is proven for every program, not tested on some (section 4).
3. **One engine cannot disturb another.** The picture above is one run. Behind it, shared memory runs on a fixed time schedule. Two machine-checked proofs on the RTL, joined by a short written argument, cover the whole chip under four rules that we list (section 4).
4. **Protocols picked later needed no new hardware.** Of 16 protocols picked after the design was fixed, 15 passed a hidden test on the first try. The 16th met a fault in its test (section 7).
5. **The programs run on the gates.** We replay the firmware test suite, pin for pin, on the netlist of the closed layout (section 5).

### Words used below

| Word | Meaning |
|---|---|
| tick | one period of an engine's clock divider: 2 or more chip clocks. An instruction takes one tick plus its delay |
| side-set | an instruction can also set a few pins, at the same moment as its main work |
| ring | a queue in the shared data memory. It refills an engine's small FIFO without the host |
| rota | the fixed order in which engine 0, engine 1 and the host use the data memory |
| slow corner | the worst case for speed: slow transistors, 1.08 V, 125 °C. *Slack* is the time left over there |
| PIO | the programmable I/O blocks of the Raspberry Pi RP2040 and RP2350, the best-known design of this kind |
| netlist | the logic gates of the finished layout |

## 3. Architecture

![Lyrebird block diagram](img/architecture.svg)

**Two engines.** Each has a private 256-word instruction SRAM, registers X and Y, input and output shift registers, a 16-bit timer and two small FIFOs. Instructions are 32 bits: opcode, delay, side-set and operand. There are 17 opcodes. The instruction fetch is pipelined, so a tick is at least 2 clocks and each engine peaks at 30 million instructions per second.

**The parts PIO does not have:**

| Unit | What the program can set | Used by |
|---|---|---|
| Line coder, both directions | NRZ, NRZI or Manchester; inversion; bit stuffing after N bits; differential pair | USB, Ethernet, HDLC |
| CRC unit, two banks | width (32 bits in bank A, 16 in bank B), polynomial, initial value, reflection, final XOR, residue check | USB uses both banks in one packet: CRC-5, then CRC-16 |
| Resynchronising clock divider | re-centres the sampling point on every input edge | Ethernet and USB receive, UART |
| `WAIT ... timeout` | a wait that branches away when the timer runs out | every protocol with an unreliable peer |
| `MATCH` and `JTAB` | masked compare of the newest 16 received bits; jump table on a bit field | start-frame delimiter, packet identifiers |
| Line force | a line state that queues *behind* the data still being sent | USB end-of-packet, Ethernet end-of-frame pulse |

The line force shows how we worked. USB ends a packet by holding both wires low. An early version had a bit for exactly that. A review pointed out that this was a USB feature in disguise, so we replaced it with "after the queued data, hold any state for as long as the program says". Ethernet then used it unchanged.

**Memory.** The engines share a 512-word data SRAM on a fixed rota: engine 0, engine 1, host, repeat. An engine gets its slot whether or not the others use theirs. Rings in this memory feed the FIFOs, and one engine's output ring can feed another engine's input.

**Host.** Any microcontroller with SPI can load programs, start both engines on the same clock, single-step them and stream data ([`docs/host.md`](../host.md)).

### Compared with PIO and the TI PRU

| | RP2040 / RP2350 PIO | TI PRU (ICSSG, AM64x) | Lyrebird |
|---|---|---|---|
| Engines | 8 / 12 state machines | 2 PRU cores plus 4 auxiliary cores | 2 |
| Program memory | 32 instructions, shared by 4 state machines, so a new program for one must fit beside the others | 12 KB per PRU core | 256 instructions per engine, private: this is what makes the reload in section 1 possible |
| Manchester, NRZI, bit stuffing | in program code | in program code; Manchester decoding exists for sigma-delta inputs only | programmable hardware, both directions |
| CRC | none in PIO; the DMA engine offers CRC-32 and CRC-16-CCITT | hardware for three fixed polynomials | hardware, any polynomial |
| Clock recovery | in program code (`WAIT` on an edge) | in program code, or fixed-function capture units | divider re-centres on edges |
| Timing contract | 1 cycle plus delay | general-purpose core | 1 tick plus delay, proven on the RTL |
| General computing | minimal | full 32-bit processor with multiplier | minimal: add, subtract, and, or, xor |

The other two chips have more engines and faster clocks, and the PRU is the stronger general-purpose processor. Lyrebird spends its area on needing fewer instructions per bit. Sources: RP2350 datasheet, chapter 11 and section 12.6; TI SPRUIM2, sections 6.4.1.1 and 6.4.6.2.2.

## 4. How we know it works

*This shows that the RTL behaves like the model, and that the model speaks the protocols as outside decoders and real recordings understand them. It does not show voltage levels, or a conversation with a live device.*

AI tools wrote both the reference model and the RTL (section 8). Agreement between the two is therefore not enough, and the verification is built around that problem. It has two halves: *does the chip equal the model*, and *is the model right*.

| Question | Method | Result |
|---|---|---|
| Is the model right? | Every program is checked. For 89, an outside tool takes part: sigrok, scapy, tshark or a CRC library. For some devices it reads the bus, and a model of ours checks the commands. The other 13 have only a reference written here ([list](../protocols.md)) | 2,228 tests pass, none skipped, no expected failures ([run 51248870421](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51248870421)) |
| Does the RTL equal the model? | Lockstep: random programs, random power-up state and random host traffic. 179 of the model's 206 state elements are compared on every clock; the other 27 sit inside the SPI and memory ports and are checked through the pins | 534 tests pass; one expected failure marks those 27 ([run 51195104791](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51195104791)) |
| Do the *gates* equal the model? | The firmware tests replayed on the netlist of the layout | section 5 |
| Does it hold for *all* programs? | Unbounded formal proofs on the RTL | timing contract, instruction fetch, reset, FIFOs, engine isolation, ring bounds |
| Would we notice a bug? | Mutation testing: change the RTL in every way the tool knows, and require a test to fail | 3,229 of 3,474 mutants killed; the other 245 are classified as equivalent ([tables, and the hole this exposed](../verification/mutations.md#generated-campaigns-in-total)) |
| And in the engine's control logic? | 22 bugs planted by hand, because the tool does not cover this part | All 22 caught ([list](../verification/mutations.md)) |

**The timing contract is a theorem.** For any program, an instruction retires on exactly the (1 + delay)-th divider tick after the one before it, unless it stalls. A stalled instruction changes nothing and keeps its delay. The solver proves this from any power-up state, with no limit on run length.

**Isolation is proven for the whole chip, in two halves.** Under four rules, listed below, load any other program and any other configuration into one engine: the pins of the other engine do not change, on any clock. The proof compares two copies of the machine. The host sends both the same frames on the same clocks, but the words meant for the first engine may differ in every bit. The two halves meet at the engine's ports, where a [short written argument](../verification/formal.md#isolation-between-the-engines) joins them:

1. *The engine.* Two copies of the real engine get the same inputs. All their state and all their outputs stay equal.
2. *Everything around it.* Two copies of the real chip, with SPI host, registers, memory rota, rings and pin logic, in which both engines are replaced by a black box that may do anything at all. One black box behaves the same in both copies, the other does not. Every input of the first one, and every pin it owns, stays equal.

The black box is what makes the second half small enough to solve. It also makes the result stronger, because it covers every program and even engines that we did not design. Both halves run in under a minute and have no limit on run length.

The proof has four rules, and each one names a deliberate way for engines to talk to each other:

- the program does not use the shared interrupt flags;
- it does not read pins that the other engine drives, and the other engine does not drive its pins;
- the engines' rings do not overlap in memory and are not chained into each other;
- the host does not pop the other engine's receive queue, and if it pushes data to that engine, the engine's output ring is on in both cases or off in both.

**Isolation makes live reload safe.** The run in section 1 is a test of this. It also showed what a reload has to do. A restart clears the program counter and the queues, but not the registers, the line settings or the pin levels. Without a clean-up, the previous program leaks into the next one, so the host first runs a short clean-up program on the stopped engine.

A test changes every kind of state in an engine on purpose, reloads it, and compares it with an engine that never ran. A new program can see one difference: if the old program used side-set pins, the new program's side-set pins are driven low from its configuration on, not from its first instruction on ([test](../../sw/tests/test_fw_live_swap.py), [how to reload](../host.md#reloading-one-engine-while-the-other-runs)).

**The proofs are tested too.** 46 bugs planted in the RTL must each make a proof fail, and all 46 do ([`formal/mutate.py`](../../formal/mutate.py)). Seven of them open a hidden path between the engines through the shared logic ([list](../verification/formal.md#planted-bug-kills-formalmutatepy-patches-applied-to-a-copy-of-rtl), marked N2), such as a memory rota that skips a slot nobody needs. That one is a tempting optimisation, and it would break the isolation.

**Signals we did not make.** A test that generates its own input can share a misunderstanding with the program. So we also replay 31 public logic-analyzer recordings of real devices into the chip's pins: RFID cards, remote controls, a PC keyboard, lighting controllers, a CAN board and the CAN bus of a boat. For the 15 RFID cards, one engine reads the card while the other listens to the serial port of the commercial reader that was reading it at the time, and the two report the same tag number for every card. All results, including the frames we lose, are in [`real-captures.md`](../verification/real-captures.md).

**What this found.** Five examples, and section 5 adds a sixth:

- *A bug in the specification.* The clock-recovery rule placed the sampling point one clock off centre at odd divider settings. Nothing disagreed with the model, because the model was the thing that was wrong. A sweep of transmitter frequency error found it: 10BASE-T reception failed at -100 ppm. After the fix it works over the whole range that we sweep, 15 % slow to 15 % fast ([sweep](../protocols.md)).
- *A receiver that depended on luck.* The Manchester decoder assumed that the first pulse it saw was the first half of a bit. A frame that lost an odd number of preamble bits vanished. The fix needed no new state: two equal half-bits in a row can only straddle a bit boundary, so the decoder shifts by one half-bit when it sees them.
- *A hole that mutation testing found.* When the host writes a program word, the fetch pipeline must wait 2 clocks for the memory. We deleted that wait, and the lockstep tests still passed: the RTL was right, but nothing checked it, because an SPI host is too slow to hit the 2-clock window. A proof now shows that no engine ever runs a stale instruction, and that the wait is exactly as long as the ISA says.
- *Three bugs that only real devices showed.* Our RFID reader passed all its synthetic tests, but on the recordings it read nothing: we had assumed the wrong polarity. Once that was fixed, it still lost every second frame, because it gave up its lock after each one. Our keyboard receiver took a busy PC, which holds the clock line low, for a broken keyboard, and lost 10 of 18 bytes. All three fixes are in the programs only and added no instructions.
- *A gap in our own tests.* One planted bug in `MATCH` survived the random tests in one run and died in the next, with no change to the RTL. Random programs used `MATCH` too rarely. The suite now aims at it on purpose.

Details: [`mutations.md`](../verification/mutations.md), [`formal.md`](../verification/formal.md), and the mismatch log in the [`notebook`](notebook.md).

## 5. The firmware runs on the gates

*This shows that the finished layout's netlist drives the same pins as the model in every firmware test. The full replay has no gate delays. Three programs also run with the real delays, and static timing analysis in section 6 covers every path.*

Gate-level simulation usually means one short smoke test, because it is slow and test benches are hard to move. We have that test too: the flow replays 63,366 clocks on every layout. We wanted every firmware test on the gates, not one.

Our firmware tests touch the model only through its 24 pins. Even the program arrives over SPI. So a small pytest plugin records every pin on every clock, and, once a test has passed, plays the same inputs into the gate-level netlist. The netlist starts from random flip-flop and SRAM contents and must drive the same outputs on every clock.

This carries the decoder's verdict over to the gates. If sigrok accepts the waveform as a valid USB packet and the netlist produces the identical waveform, then the netlist, apart from gate delays, sends a valid USB packet.

Result on the netlist of `v6-closes`: **1,283 chip runs from 1,145 tests match on every output pin at every clock. That is 589.3 million clocks, or 9.82 seconds of chip time, and covers all 107 firmware files** ([run 51680790637](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51680790637)).

- The 31 recordings of real devices from section 4 are included, so the netlist reads the signals of real cards, remote controls and buses too.
- Programs that a test broke on purpose are included. The gates must be wrong in exactly the same way as the model, and they are.
- Three runs are left out, because their tests build a chip with three engines.

**It found a bug that every other test had missed.** Two programs ended with a jump to a label *after* their last instruction, on the belief that the hardware loop would catch it. It does not: the chip runs whatever word the memory holds there. In the model, unwritten memory was zero, and zero happens to mean "jump to 0", so both programs worked by accident. On the gates that memory is random, and the direction pin of the stepper driver was wrong. We fixed the programs, made the assembler reject such a jump, and now fill the model's memories with random words too.

Two checks show that the comparison can fail. Flipping a single recorded bit is reported at that clock. And one firmware test puts an old clock-recovery rule back into the model to show that it would lose a frame; there the netlist must disagree, and it does.

**With real delays.** The replay above gives every gate no delay. A second simulation uses the delay of every wire, gate and memory, as extracted from the layout. Three programs run in it at 60 MHz: SPI, I2C, and SPI and UART side by side on the two engines. In the slow, typical and fast corners together that is 392,196 clocks. No pin differs from the model, and no setup or hold check fires ([run 51689586257](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51689586257)).

An ignored delay file would give the same perfect result, so we checked that the delays are really there. The simulator applied every entry, and one slow path agrees with static timing analysis to within 1 ps. Seven planted timing faults, such as a late clock buffer or a clock that is too fast, all show up as wrong pins ([method and limits](../../test/sdf/README.md)).

Method and full table: [`docs/verification/gate-level.md`](../verification/gate-level.md).

## 6. Physical design

| Tag `v6-closes`, [run 51655282802](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51655282802) | |
|---|---|
| Contents | 2 engines, line coders, CRC units, SPI host, 3 SRAM macros |
| Setup slack at 60 MHz: slow / typical / fast corner | +1.574 / +6.930 / +10.041 ns |
| Hold slack: slow / typical / fast corner | +0.817 / +0.500 / +0.234 ns |
| Routing violations, antenna violations, LVS errors | 0, 0, 0 |
| Largest voltage drop to any cell, supply and ground added: default activity / every signal toggling every clock | 15 mV / 66 mV, of the 120 mV between the nominal supply and the slow corner |
| Tiny Tapeout precheck, with the main KLayout design rule table on the final GDS (density is not in that table) | pass |
| Tiny Tapeout gate-level test | pass |
| Logic cells / SRAM / core area | 0.605 / 0.179 / 1.208 mm² |
| Power at 60 MHz, the flow's default activity: typical corner / fast corner, which the voltage drop uses | 16 / 20 mW |

Where the logic goes, after synthesis and before the layout tools add buffers:

| Part | Area | Share |
|---|---|---|
| Two engines | 0.276 mm² | 69 % |
| of which line coders, CRC units and clock dividers | 0.070 mm² | 17 % |
| Host interface: SPI and configuration registers | 0.076 mm² | 19 % |
| Memory rings and host access to memory | 0.044 mm² | 11 % |
| Pins, synchronisers and the rest | 0.006 mm² | 1 % |

The units that PIO does not have take a quarter of each engine. Layout then grows the logic by half, from 0.403 to 0.605 mm². Most of that is 0.171 mm² of buffers that fix setup and hold times.

Five lessons may help others on this process.

**Routing is the limit, not area.** Signals may use Metal2 to Metal4 only, so Metal3 is the only horizontal layer. Our first three-engine floorplan filled 63 % of the free area, as predicted, and could not be routed: Metal3 was at 95 to 100 % of its usable capacity. That result set the engine count to two.

**The process files leave out about half of the wire load.**

- *Symptom.* The timing repair tool reported +0.82 ns and stopped. The final extraction then found -3.63 ns on the same netlist.
- *Cause.* The technology file has no coupling between neighbouring wires. On Metal3 it gives 0.92 × 10⁻⁴ pF/µm; a fit to 23,013 extracted nets gives 2.15.
- *Fix.* We put the fitted values into the configuration. The tool's own estimate becomes -4.03 ns, so it sees the problem and repairs it.

Any dense design on this process can use the same few lines ([method and values](../research/rc-correlation.md)).

A second default hurt in the same way. The cell library asks for at most 8 loads per output, and that silently overrides the flow's own setting. Raising it to 32 improved the estimated slack before routing from +0.26 to +1.50 ns ([commit with the measurement](https://github.com/xiuruichen/Jane-Street-ASIC/commit/90f6e7e)).

**Area-first synthesis turns fast adders back into slow ones.** The option that made the logic small enough to route also rebuilt our 32-bit adder as a ripple chain, 4.17 ns long. Writing a prefix adder out by hand and marking each node `keep` cut that to 1.76 ns.

**The repair tool can build the critical path itself.** After one RTL change the slack fell to +0.667 ns. The worst path ran through 48 buffers in a row, 46 of them inserted by timing repair, each driving only the next. OpenROAD adds such buffers but does not remove them again. We wrote a replacement step that repairs, removes the chains, and repairs once more. With the same RTL, the longest chain of any kind went from 49 buffers to 9 and the slow corner from +0.667 to **+1.585 ns**. The final build, made with a newer release of the flow, has +1.574 ns ([method and comparison](timing-history.md#collapsing-the-repair-tools-own-buffer-chains)).

**When the voltage-drop tool fails, solve the grid yourself.** The flow's own step stops on a false short at the SRAM macros, in our chip and in the unmodified Tiny Tapeout SRAM example. We extract the power grid and the power of every cell from the layout, and a script of about 150 lines solves the resistor network. It works on any layout run ([`voltage-drop.md`](../verification/voltage-drop.md)).

**The result can be rebuilt.** We ran the whole flow on two commits with the same RTL. Both runs produced the same final netlist, byte for byte (SHA-256 `a74e8d46…`; runs [51632613488](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51632613488) and [51655282802](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51655282802)). The layouts match too: the GDS files, 4.6 million records each, are equal in everything but the date stamps ([`gds_same.py`](../../scripts/gds_same.py)). An earlier release of the flow (tag `v5-closes`) gave a netlist that differs only in antenna diodes and in fill and decoupling cells.

Every layout run, including the ones that failed, is in [`spike-results.md`](../research/spike-results.md). How the timing closed, step by step, is in [`timing-history.md`](timing-history.md).

## 7. Protocols

102 programs in `sw/firmware/`, plus five files there that repeat or support a counted one (`uart_tx`, `uart_rx`, `ws2811_tx`, `spdif_line`, `spi_sink`). Of the 102, 79 cover 60 families (56 protocols and 4 signal utilities), and 23 are device or framing variants. The [protocol matrix](../protocols.md) lists each one with its instruction count, rates, decoder and limits.

| Group | Examples | Checked by |
|---|---|---|
| Packet networks | low-speed USB control endpoint, 10BASE-T transmit and receive, CAN, FlexRay, HDLC, LIN | sigrok, scapy, tshark, crcmod |
| Board buses | SPI and I2C (controller and target), 1-Wire, I2S, MDIO, SMBus, LPC | sigrok |
| Debug ports | JTAG, SWD, AVR PDI, STM8 SWIM | sigrok, device models |
| Lighting, motor and sensor | WS2812, DMX512, DALI, DShot600, SENT, BiSS-C, SSI | sigrok, pulse-timing references |
| Radio and infrared | RC-5, RC-6, NEC, Sony SIRC, EM4100, DCF77, Oregon Scientific | sigrok, reference decoders |

**See it yourself.** The [playground](https://xiuruichen.github.io/Jane-Street-ASIC/playground.html) assembles and runs programs on the real model in the browser. [`docs/ethernet.md`](../ethernet.md) follows one UDP frame from firmware to a capture file that Wireshark opens.

### Was it designed for them, or is it flexible?

The fair test is a protocol that arrives after the hardware is finished, that nobody picked because it is easy, and that is judged by a test the programmer cannot see. We ran that test 16 times.

**The blind round.** A public random beacon picked 8 device protocols from sigrok's catalogue. The other 8 are every remaining protocol there whose signalling was new to us and fits the pins. One AI agent wrote a test for each, and we published the hashes. A second agent got the chip's manual, the assembler, the model and a one-page request per protocol. It could also look up public data sheets, and opened three. It never saw a test or a verdict, and its command log shows no access to either. It wrote all 16 programs in 35 minutes, each 8 to 72 instructions long.

- **15 of 16 passed on the first try**, with no change to the hardware, the assembler or the model. Among them are an AC'97 audio controller locked to the codec's clock, an EEPROM on a three-wire bus of its own, a processor trace port and a two-device JTAG chain.
- The 16th, an EM4305 RFID writer, failed its test. We looked into it after seeing that result and found the fault in the test: it also rejects its own correct waveform after a slightly longer pause. The same program, unchanged, passes the corrected test. We still count it as a miss.
- All 16 runs also match, pin for pin, on the RTL and on the gates of the finished layout.

Both agents are the same AI model, so they could share a misreading; sigrok's decoders are the independent check. [Results, tests, programs and the audit of the author](../process/blind-round/results.md) are public, and one CI workflow repeats the round.

**FlexRay** came late too. We chose the automotive bus after the `v3-closes` layout had closed. Its transmitter took 40 instructions and no hardware change. The chip computes the 24-bit frame CRC, which was only a matter of loading other parameters; the host computes the short header CRC. sigrok decodes the frames with both CRCs correct. Our constants came from that same decoder, so this shows that the hardware fits, not that we read the FlexRay specification correctly.

Next, people outside the project will pick protocols for us. We will publish what they asked for and what happened, failures included.

Some things do not fit, and the matrix says so. The receive coder removes stuffed bits after a run of ones, but CAN stuffs after five equal bits of either value, so CAN reception does that work in program code. Full-speed USB (12 Mb/s) is not implemented.

## 8. How AI was used

AI tools wrote the code, tests and documents. Claude Code (Claude Opus and Claude Sonnet models) did most of the work. OpenAI Codex and OpenCode with a DeepSeek model reviewed and audited it. A human set the goals, made the decisions on scope and approved the milestones. The full list is in [`ai-tools.md`](../process/ai-tools.md).

The working rules that mattered:

- **Nobody marks their own work.** One agent implements and another reviews. At milestones a third scores the repository as a competition judge. The scores were harsh at first (verification: 3 out of 10), and the unedited log is public: [`judge-log.md`](../process/judge-log.md).
- **Outside referees.** sigrok, scapy, tshark, CRC libraries and formal solvers do not share our misunderstandings.
- **Decide on numbers.** Limits and fallbacks were written down before the run that tested them ([`risk-register.md`](../process/risk-register.md)).

The clock-recovery bug in section 4 shows why. AI tools had written the rule, the model and the RTL, so all three agreed and all three were wrong. Sweeping the sender's clock error over a range found it, because a receiver must work there no matter what the model says.

## 9. Known limitations

- **No silicon and no FPGA run yet.** All results are from simulation, formal proof and layout analysis. A [bitstream](../../fpga/README.md) for a small Artix-7 board builds in CI at 40 MHz, but it has not run on a board.
- **Bring-up is planned, not done.** The first step on silicon is to read a fixed identification word over SPI, which checks clock, reset and wiring. Then a UART program at 115,200 baud, then the live reload of section 1 with a logic analyser on the sound pins ([steps](../info.md#how-to-test)).
- **Gate-level simulation shows equality on the waveforms we ran**, not on all of them. Only three programs ran with real gate delays; for every other path, timing rests on static analysis.
- **Isolation holds under the four rules in section 4.** The step that joins its two halves is an argument on paper, not a third machine proof.
- **Voltage drop is an average figure.** It does not cover the short dip when many cells switch at once, or the resistance outside our tile.
- **112 pins exceed the slew limit** in the slow corner, 3 in the typical corner and 3 in the fast corner (`metrics.json` of the layout run). One output of an instruction memory carries 2 % more capacitance than its limit in the fast corner. Setup and hold are met.
- **Mutation testing** covers the coders, CRC, shifter, fetch, divider and memory rings with every mutant that our tool generates, but the engine control logic only with 22 hand-planted bugs. Eight of the 245 equivalents rest on rules about how the engine uses the line coder; the lockstep tests exercise those rules, but no proof covers them.
- **13 programs have only a reference that we wrote**, because no public decoder exists for them or we found none.
- **Ethernet and USB are checked as digital signals.** Voltage levels and pulse shapes are not tested, and no live device has been connected. The recordings of real devices in section 4 cover listening only, and not these two protocols. A real connection needs an external transceiver or magnetics.
- **FlexRay is a frame transmitter only**: no slot schedule and no clock synchronisation. Its layout was checked against sigrok's decoder, not against the specification text.

## 10. Where to look

| For | Open |
|---|---|
| Instruction set and assembler | [`docs/isa.md`](../isa.md), [`docs/pasm.md`](../pasm.md) |
| Host interface | [`docs/host.md`](../host.md) |
| Every protocol and its check | [`docs/protocols.md`](../protocols.md) |
| The blind round | [`results.md`](../process/blind-round/results.md) |
| Verification | [`docs/verification/`](../verification), [`formal/`](../../formal), [`test/lockstep/`](../../test/lockstep) |
| RTL | [`rtl/`](../../rtl) |
| Experiments, failures and decisions | [`notebook.md`](notebook.md), [`spike-results.md`](../research/spike-results.md) |
