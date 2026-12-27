# Lyrebird: a protocol-emulator ASIC

[One-page summary](docs/summary.md) · [Write-up](docs/writeup/lyrebird.md) · [Film (1 min)](https://xiuruichen.github.io/Jane-Street-ASIC/lyrebird.mp4) · [Live reload demo](https://xiuruichen.github.io/Jane-Street-ASIC/live.html) · [Playground in the browser](https://xiuruichen.github.io/Jane-Street-ASIC/playground.html) · [Website](https://xiuruichen.github.io/Jane-Street-ASIC/) · [Protocol matrix](docs/protocols.md) · [Instruction set](docs/isa.md)

**A small array of cycle-exact bit engines that speaks serial protocols as firmware, with line coding, CRC and clock recovery in programmable hardware instead of in the program.**

Entry to the [Jane Street protocol-emulator ASIC competition](https://blog.janestreet.com/protocol-emulator-asic-competition/). IHP SG13 CMOS5L through Tiny Tapeout, 8x4 tiles, 60 MHz.

![Two unbroken sine waves from one engine above five reloads of the other](docs/writeup/img/live-reload.svg)

One engine plays 48 kHz sound while the host loads five protocols into the other, one after the next. No edge of the sound moves by even one clock, on the model, the RTL and the gates of the finished layout ([gate run](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51749356591)). [Repeat it in your browser](https://xiuruichen.github.io/Jane-Street-ASIC/live.html).

What is different from a PIO-style engine:

- **Fewer instructions per bit.** Raspberry Pi's [PIO program](https://github.com/raspberrypi/pico-examples/blob/master/pio/manchester_encoding/manchester_encoding.pio) spends 4 instructions on every Manchester bit. Here, one `out line, 32` sends 32 coded bits and updates the CRC on the way. The same coder does NRZ, NRZI, bit stuffing and differential pairs, and the CRC unit takes any polynomial.
- **Timing you can read.** An instruction takes one tick (one period of the engine's clock divider) plus the delay written in it, unless it has to wait for data or a pin. A formal proof shows this for every possible program.
- **Engines that do not disturb each other.** Shared memory runs on a fixed rota. Load any program into one engine, and no edge of the other moves, as long as four rules keep the two from sharing pins, flags or queues. One machine-checked proof on the RTL covers the complete chip with both engines ([the rules](docs/verification/formal.md#isolation-between-the-engines)). The run above is one [test](sw/tests/test_fw_live_swap.py) of it.
- **Decisions at packet speed.** Waits have timeouts, `MATCH` compares the newest 16 bits under a mask, and `JTAB` jumps through a table in the program.

No block in the chip is dedicated to one protocol. USB, Ethernet, CAN, FlexRay, I2C and the rest are programs.

**Try your own.** Edit [`example.pasm`](examples/new-protocol/example.pasm), run one command, and a separate receiver checks the wire: [`examples/new-protocol/`](examples/new-protocol).

Short of time? Read the [one-page summary](docs/summary.md), then sections 1 and 2 of the [write-up](docs/writeup/lyrebird.md).

## Status at a glance

| Deliverable | State | Evidence |
|---|---|---|
| Chip layout | ✅ | Tag `v6-closes`: slow-corner setup slack +1.574 ns at 60 MHz, no routing, antenna or LVS errors, Tiny Tapeout precheck (with the main KLayout DRC rule table) and gate-level test pass ([run 51655282802](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51655282802)) |
| Protocol firmware | ✅ | 120 programs in 74 families (69 protocols and 5 signal utilities); an outside tool or library takes part in checking 97 programs, and 23 have only a reference written here ([matrix](docs/protocols.md)) |
| Protocols picked after the design was fixed | ✅ | Blind round: 16 protocols, hidden tests, an author who saw neither the tests nor our firmware. 15 passed on the first try; the 16th was failed by a fault in its test and passes the corrected one unchanged ([results](docs/process/blind-round/results.md)) |
| Protocols invented for the test | ✅ | Invented round: AI sessions that did not know the chip made up 50 protocols, 32 were drawn at random, and another session of the same AI model wrote firmware from the descriptions and the chip's manual, without the tests. First score 23 of 32. All 9 fails trace to one fault in our comparison of model and RTL. We corrected it after the scores were known; then all 32 unchanged submissions pass, on the RTL and on the netlist ([results and limits](docs/process/invented-round/results.md)) |
| Firmware on the gate-level netlist | ✅ | 1,338 firmware tests, including 31 recordings of real devices, replayed on the netlist of `v6-closes`: every output pin equals the model on every one of 672 million clocks. All 127 program files ran. ([Method and results](docs/verification/gate-level.md)) |
| Netlist equals RTL | ✅ | Solver proof, without simulation: the final routed netlist of `v6-closes` gives the same outputs, next state and memory inputs as the RTL, for any input and any number of clocks after reset. 9,037 of 9,037 obligations proved, by two solvers; 11 of 11 planted netlist faults caught ([method and assumptions](formal/lec/README.md), [run 51752125025](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51752125025)) |
| Netlist with real delays | ✅ | SPI, I2C, and SPI with UART run at 60 MHz with the wire, gate and memory delays extracted from the layout, in the slow, typical and fast corner: 392,196 clocks, no pin differs, no setup or hold violation. Seven planted timing faults are all caught ([method](test/sdf/README.md), [run 51689586257](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51689586257)) |
| Real devices | ✅ | 31 public logic-analyzer recordings replayed into the chip model and the netlist: 15 RFID cards, 9 remote-control recordings, 3 CAN, 2 of a keyboard and 2 of lighting controllers. Every card number matches what a commercial reader reported ([results and losses](docs/verification/real-captures.md)) |
| Model and assembler | ✅ | `sw/lyrebird/`: 2,504 tests pass, none skipped. 91 more test the model at one clock per tick, which the chip does not support, and are left out ([run 51749356625](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51749356625)) |
| RTL equals model | ✅ | Lockstep on random programs: 542 tests pass; one expected failure marks the 27 state elements that are checked only through the pins ([run 51894636271](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51894636271)) |
| Whole chip under random host traffic | ✅ | 2.28 billion clocks of random and directed traffic at the pins. The RTL equals the model on every output pin wherever the two are compared (1.46 billion clocks). In 4,000 pairs of runs that differ only in what the host sends to engine 0, engine 1's pins and received words never differ. 20 of 22 planted faults caught; the other two should not be visible at the pins ([method and limits](test/chip_random/README.md), [run 51749510123](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51749510123)) |
| Timing known before a program runs | ✅ | A tool reads a program and gives the smallest and largest number of clocks between any two pin events, for all 127 program files. 1.2 million gaps recorded on the model lie inside these bounds, and 96% of the maximums were really reached ([method and limits](docs/verification/pin-timing.md), [run 51894359053](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51894359053)) |
| Formal proofs | ✅ | Timing contract, instruction fetch, reset, FIFOs, isolation of the engines on the whole chip with both real engines, ring bounds; 46 of 46 planted bugs caught ([formal](docs/verification/formal.md)) |
| Mutation testing | ✅ | Coders, CRC, shifter, fetch, divider and memory rings: 3,229 of 3,474 generated mutants killed, all 245 survivors classified as equivalent, 8 of them under a rule that no proof enforces yet (CI runs [51169400944](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51169400944) and, for the three modules whose checks were then extended, [51287898191](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51287898191)). Engine control logic: 22 of 22 hand-planted bugs caught ([mutations](docs/verification/mutations.md)) |
| FPGA or silicon | ⏳ | None yet. A bitstream for a Cmod A7-35T builds in CI at 40 MHz ([fpga](fpga/README.md)). It has not run on a board |

The RTL has not changed since `v5-closes` (Dec 22). Only firmware, tests and documents change now.

## Quick start

Python 3.12 or newer, from the repository root:

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -e "sw[dev]"

# Assemble a program, look at it, and print its exact timing
python -m lyrebird.asm sw/firmware/uart_tx_line.pasm -D BAUD=115200 -o uart_tx.json
python -m lyrebird.asm --disasm uart_tx.json | head
python -m lyrebird.asm --timing sw/firmware/uart_tx_line.pasm

# Run it on the cycle-exact chip model, loaded over the SPI pins, and decode the TX pin
python - <<'PY'
import sys; sys.path.insert(0, "sw/tests")
from fw_helpers import Bench, build
from lyrebird.refdec import uart_decode
from lyrebird.trace import write_vcd
b = Bench(n=2); b.add_net("tx", lambda b: b.pin(14))
b.load(0, build("uart_tx_line.pasm", BAUD=115200), tx_ring=(0, 32)); b.host.start(1)
b.host.tx_push(0, list(b"Hello, Lyrebird!"))
bit = 60e6 / 115200
b.run(16 * 10 * bit + 2000)
print(bytes(v for v, ok in uart_decode(b.rec.changes["tx"], bit, b.host.cycle)))
write_vcd("tx.vcd", b.rec, ["tx"])              # one clock is drawn as 1 ns
PY

# Decode the same waveform with a tool we did not write (115200 baud * 1e9/60e6 = 1920000)
sigrok-cli -i tx.vcd -I vcd -P uart:rx=tx:baudrate=1920000 -A uart=rx-data
```

The Python step prints `b'Hello, Lyrebird!'`. To run the checks, use `./scripts/judge_replay.sh`: model, formal and lockstep in about two minutes ([what it proves](docs/judge-replay.md)).

## Architecture

```mermaid
flowchart LR
  HOST["Host MCU"] -->|SPI| SPI["SPI target and registers"]
  subgraph CORE[Lyrebird]
    SPI --> E0 & E1
    subgraph E0[Engine 0]
      IM0[("256 x 32 program SRAM")] --> FE0["fetch, ALU, shifters, timer, FIFOs"]
      FE0 --- LC0["line coder, CRC A/B, resync divider"]
    end
    subgraph E1[Engine 1]
      IM1[("256 x 32 program SRAM")] --> FE1["fetch, ALU, shifters, timer, FIFOs"]
      FE1 --- LC1["line coder, CRC A/B, resync divider"]
    end
    DM[("512 x 32 data SRAM, fixed rota")]
    SPI <--> DM
    E0 <-->|rings| DM
    E1 <-->|rings| DM
    IRQ["8 shared flags"] --- E0 & E1
  end
  E0 & E1 <--> PINS["16 protocol pins"]
  IRQ --> IRQP["interrupt pin"]
```

- **Engine.** 17 opcodes in 32-bit instructions: opcode, delay, side-set, operand. The fetch is pipelined, so a tick is at least 2 clocks: 30 million instructions per second per engine at peak.
- **Line port.** `out line` and `in line` move bits through the coder. The CRC unit reads the same stream.
- **Memory.** Each engine has its own program SRAM. Engine 0, engine 1 and the host take turns on the data SRAM. One engine's output ring can feed the other engine, so a UART-to-SPI bridge needs no host.
- **Host.** SPI mode 0, at most a quarter of the chip clock ([`docs/host.md`](docs/host.md)). The host loads programs, starts both engines on one clock and can single-step them.
- **Pins.** Eight bidirectional, five inputs, three outputs, with a fixed map.

The write-up [compares the design with PIO and the TI PRU](docs/writeup/comparison.md). Both have more engines, and the PRU computes far better.

## Verification strategy

AI tools wrote both the model and the RTL, so agreement between the two is not enough.

| Layer | Question | Where |
|---|---|---|
| Outside decoders (sigrok, scapy, tshark, crcmod) | Is the protocol right? | [`sw/tests/`](sw/tests) |
| Recordings of real devices | Does it read signals that we did not generate? | [`real-captures.md`](docs/verification/real-captures.md) |
| Lockstep with random programs | Does the RTL equal the model, clock by clock? | [`test/lockstep/`](test/lockstep) |
| Random traffic at the pins of the whole chip | Is a word ever lost, or one engine disturbed? | [`test/chip_random/`](test/chip_random) |
| Static pin timing | How early or late can an edge be? | [`scripts/timing/`](scripts/timing) |
| Unbounded formal proofs | Does it hold for all programs? | [`formal/`](formal) |
| Netlist proof | Did synthesis and layout keep the logic of the RTL? | [`formal/lec/`](formal/lec) |
| Firmware on the netlist | Do the gates equal the model? | [`test/gl/`](test/gl) |
| Mutation testing, planted bugs | Would the tests notice a bug? | [`mutations.md`](docs/verification/mutations.md) |

## Known limitations

- There is no silicon and no FPGA run. USB and Ethernet are checked as digital signals, without electrical levels or live peers.
- Voltage drop is computed as an average (15 mV at the default activity, 66 mV if every signal toggles on every clock), not as a dynamic dip ([method](docs/verification/voltage-drop.md)).
- 112 pins exceed the slew limit in the slow corner, 3 each in the typical and fast corners, and one memory output exceeds its capacitance limit by 2 % in the fast corner. Setup and hold are met.
- Full-speed USB is not implemented.

The write-up has the [full list](docs/writeup/lyrebird.md#8-known-limitations).

## How AI was used

AI tools wrote the code, tests and documents: mostly Claude Code (Claude Opus and Claude Sonnet), with OpenAI Codex and OpenCode for review and audit. A human sets the goals, decides scope and approves milestones. Separate agents implement and review, and an agent acting as a competition judge scores the repository at milestones; that [log](docs/process/judge-log.md) is public and unedited. Tools and controls: [`ai-tools.md`](docs/process/ai-tools.md). Risks and fallbacks: [`risk-register.md`](docs/process/risk-register.md).

## Repository map

| Path | Contents |
|---|---|
| [`docs/writeup/`](docs/writeup) | the write-up, how timing closed, and the running notebook |
| [`docs/isa.md`](docs/isa.md), [`docs/host.md`](docs/host.md), [`docs/pasm.md`](docs/pasm.md) | instruction set, host interface, assembler |
| [`rtl/`](rtl) | SystemVerilog; `src/` is a generated copy for Tiny Tapeout |
| [`sw/lyrebird/`](sw/lyrebird), [`sw/firmware/`](sw/firmware), [`sw/tests/`](sw/tests) | model, assembler and host driver; programs; tests |
| [`test/`](test) | lockstep, gate-level replay, cocotb |
| [`formal/`](formal) | proofs and planted bugs |
| [`docs/research/spike-results.md`](docs/research/spike-results.md) | every layout run, including failures |

## Reproducing the GDS

The [`gds`](.github/workflows/gds.yaml) workflow runs the Tiny Tapeout flow, the precheck and the gate-level test. Its artifacts hold the submission. To run it locally, use Linux or WSL2 with Docker. The tool versions and one-time setup are in [`docs/env.md`](docs/env.md); `scripts/env.sh` expects the PDK in `~/ttsetup/pdk`.

```sh
git clone https://github.com/TinyTapeout/tt-support-tools tt
git -C tt checkout 18d837117bb87eb958fb0bd8702b498aed1652f7
. scripts/env.sh
./tt/tt_tool.py --pdk $PDK --create-user-config
./tt/tt_tool.py --pdk $PDK --harden
```

`v6-closes` was built with LibreLane 3.1.0, the version that Tiny Tapeout requires for this process, PDK `e73adb40` and tt-support-tools `18d8371` ([all versions](docs/env.md)). Everything that differs from the Tiny Tapeout template is listed in [`docs/flow-changes.md`](docs/flow-changes.md).

## Roadmap and key dates

| Date | Milestone |
|---|---|
| Dec 16, 2026 | `v0-safe`: first complete chip through precheck |
| Dec 22, 2026 | `v5-closes`: coders, CRC and memory rings in the chip, timing closed with 1.585 ns to spare |
| Dec 24, 2026 | `v6-closes`: the same RTL rebuilt with LibreLane 3.1.0, the build to submit |
| by Jan 12, 2027 | RTL freeze. Then people outside the project pick protocols for the frozen chip ([rules](docs/process/outsider-challenge.md)) |
| Jan 17, 2027 | Submission, one day before the deadline |

## Credits and licence

Project lead: xiuruichen. Max Sun contributed protocol firmware: USB endpoint zero, 10BASE-T transmit, CAN, I2C target, PS/2, JTAG and SWD. Hardware, software and documentation are under Apache-2.0: [`LICENSE`](LICENSE), [third-party material](docs/third-party.md).

> **Name change:** This project was called *Polyglot* until Dec 10, 2026. Dated records and tags up to `v3-closes` keep the old name.
