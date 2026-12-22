# Lyrebird: a protocol-emulator ASIC

Website and playground: https://xiuruichen.github.io/Jane-Street-ASIC/

> **Name change:** this project was called *Polyglot* until Dec 11, 2026. It is now **Lyrebird**, after the bird that imitates any sound it hears. The code follows since Dec 22, 2026 (`sw/lyrebird/`, `tt_um_lyrebird`, `lyrebird_chip`). Dated records (`docs/superpowers/`, `docs/research/`, `docs/process/`) and tags up to `v3-closes` keep the old name.

**A small array of cycle-exact bit engines that speaks any serial protocol as firmware, with the line coding, CRC and clock recovery in hardware instead of in the program.**

Entry to the [Jane Street protocol-emulator ASIC competition](https://blog.janestreet.com/protocol-emulator-asic-competition/). Target: IHP SG13 CMOS5L via Tiny Tapeout, 8x4 tiles, 60 MHz. Deadline: Jan 18 2027, 11:59pm AoE.

What is different from a PIO-style engine (all of it is implemented in the golden model today, and the RTL blocks are being wired into the chip; see [Status](#status-at-a-glance)):

- **The protocol machinery is a peripheral of the engine, not code.** A programmable line coder (NRZ, NRZI, Manchester, configurable bit stuffing), an any-polynomial CRC unit with two host-loaded banks, and a fractional divider that hard-resyncs on input edges (a tiny clock-recovery loop). `CFG` switches coder or CRC bank in the middle of a packet.
- **Packet-level decisions in one instruction.** `WAIT ... timeout` branches to a handler when a counter expires. `MATCH` tests the newest 16 received bits under a mask. `JTAB` jumps through a table indexed by a bit field of the shift register.
- **Engines are composable and deterministic.** Per-engine DMEM rings and engine-to-engine FIFO chaining (a UART-to-whatever bridge needs no host), zero-cost hardware wrap, and a fixed TDM memory schedule (`slot = cycle mod (N+1)`), so one engine's timing cannot depend on another's memory traffic.

No block is named after a protocol. UART, SPI, I2C, 1-Wire, WS2812, low-speed USB, 10BASE-T transmit, CAN, PS/2, JTAG, SWD and more already run as firmware on the model ([Protocols](#protocols)); the RTL is being built and checked against the model clock by clock.

## Status at a glance

| Deliverable | State | Evidence |
|---|---|---|
| ISA spec | ✅ | [`docs/isa.md`](docs/isa.md), v1.2, executable and binding; changelog in the file. Operand layouts, engine/chip model and DMEM rules are normative. |
| Golden model (engine, chip, SPI target, DMEM) | ✅ | `sw/lyrebird/`; cycle-accurate, snapshot of every state element per clk. The whole Python suite, slow tests included, runs in CI on every push that touches code, filtered by path (docs-only pushes skip it). At `49d5fef` (CI run [49893193685](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/49893193685)) the standard job, which runs with `--div-min=2` (the hardware minimum divider since the pipelined fetch), collected 2,117 tests: 2,113 passed, 0 failed, 0 skipped, 4 strict xfails (known limitations, see below), 91 deselected. The 91 deselected tests need divider 1; each has a divider-2 twin (47) or a documented limit (44), see "Tests that need divider 1" in [`docs/protocols.md`](docs/protocols.md). A missing oracle fails the job. Tagged `model-v1.1`. |
| Assembler (`pasm`) | ✅ | [`docs/pasm.md`](docs/pasm.md); words come from the same `isa.encode` the model decodes, round-trip tested. Macros, `.wrap`, `.config`, `baud=`. `--timing` analysis implemented and checked against the model. |
| Protocol firmware | 🚧 | **102 programs on the golden model: 60 distinct protocol families (56 protocols and 4 signal utilities) in 79 programs, plus 23 device or framing variants.** 13 programs have only a self-written oracle. Split table and lists: [`docs/protocols.md`](docs/protocols.md) "Breadth split" (one counting rule, stated in the matrix), model-tested at the real 60 MHz clock with spec timing asserted on the trace: UART, SPI (controller and target), I2C (controller and target), SMBus with PEC, 24xx EEPROM, 1-Wire, WS2812, SK6812, APA102, low-speed USB endpoint zero, 10BASE-T transmit, CAN transmit, JTAG, SWD, PS/2 (device and host), FlexRay transmit, IR NEC and RC-5, DMX512, MIDI, LIN, Modbus RTU, DALI, Wiegand, I2S, PDM, DShot, SENT, HDLC, MDIO, SPI flash, MAX7219, HD44780 LCD, servo, stepper, quadrature, I2C multi-master with arbitration, CAN ACK node, SMBus host, 1-Wire ROM search, S/PDIF transmit (two engines), DS1307 RTC access, Sony SIRC and RC-5 receivers, DMX512 receiver, SSI absolute encoder, STM8 SWIM, AVR PDI, DS1302, SD native command line and more. Most are checked by sigrok decoders or crcmod; self-checked ones are labelled. Full list: [protocol matrix](docs/protocols.md). 10BASE-T receive exists on the model (`ethernet_rx.pasm`) with a known hunting limitation (see [Known limitations](#known-limitations)). Low-speed USB worst-case handshake turnaround at divider 2 is 198 clks, 2.55 bit times of margin to the 300-clk limit (it was 262 clks; `docs/usb.md`, `test_usb_ls_turnaround_margin_with_stuffed_data`). Low-speed USB enumeration completes against an independent host model, and still does with the host clock off by ±5% (spec ±1.5%). |
| RTL (SystemVerilog) | 🚧 | `rtl/`. Done: fetch, 16.8 divider, wrap, all JMP conditions that need no I/O, SET/SETR, MOV (NONE/INV/REV via one shared funnel shifter), ALU, JTAB, timer, side-set, illegal-instruction flag, IN/OUT, FIFOs, WAIT and IRQ (tasks R2 to R4). The chip top (`rtl/chip.sv`: 2 engines, SPI host, SRAM macros) is on `main` and tagged `v0-safe`. Built and tested as separate blocks, not yet wired into the engine: line coder and CRC (the engine still has a tied-off CRC bank shell). Engine area is not quoted here: the figures for the engine with CRC and line coder live on branches, not on `main` (see [Decided or in progress, not on main](#decided-or-in-progress-not-on-main)). The H7 test harden gives about 120k µm² per engine at synthesis ([`spike-results.md`](docs/research/spike-results.md), "FP4 harden 7"). Mutation results: see the Mutation testing row below. Plan: [`docs/superpowers/plans/2026-12-10-phase2-rtl.md`](docs/superpowers/plans/2026-12-10-phase2-rtl.md). |
| Lockstep co-sim vs. model | ✅ for implemented ops | `test/lockstep/`: a persistent Verilator process driven by Hypothesis compares every state element to `Chip.snapshot()` every clk. Random programs (500 and 20,000 clk), random power-up state, mid-run host writes. Planted bugs are caught and shrunk to one-instruction programs. A ratchet makes the list of not-yet-compared state keys shrink only; CI fails if a legal but unimplemented op is executed. |
| Formal (SymbiYosys) | 🚧 | **Unbounded proofs on the real engine RTL, in CI** ([`docs/verification/formal.md`](docs/verification/formal.md)): for *any* program (instruction memory left fully free), every instruction retires on exactly the (1 + delay)-th divider tick and a stall consumes no delay and holds the PC; reset makes all state independent of power-up values; engine-level non-interference (different IRQ and DMEM activity cannot change an engine's pins, PC trace or state, for programs that do not read them). FIFO count, pointer and overflow rules are also proven unbounded. 29 of 29 planted bugs caught by the proofs. Not covered by formal: functional correctness of IN/OUT/WAIT/IRQ against the model, which rests on lockstep. Next: chip-level non-interference miter across engines and the host (after R5/R6). |
| Static timing tool (`pasm --timing`) | ✅ | Prints exact clocks per basic block and loop, fractional-divider jitter bounds and stall points for any program; `.timing` assertions in firmware headers fail the build if a bit period drifts. Checked against the model cycle-for-cycle on random programs ([docs/pasm.md](docs/pasm.md)). |
| 10BASE-T Ethernet transmit | ✅ (model) | UDP frame with the FCS from the on-chip CRC-32, Manchester at 10 Mb/s from a 60 MHz clock (no jitter: 3 clocks per half-bit), link pulses; pcap decoded by scapy and tshark ([docs/ethernet.md](docs/ethernet.md)). Some Clause 14 numbers are marked unverified. |
| Outsider challenge kit | ✅ (dry run) | Sealed GDS hash, commit-then-reveal protocol pick, and a script proving no RTL change between freeze and solution ([docs/process/outsider-challenge.md](docs/process/outsider-challenge.md)). Needs outside participants after the Jan 12 freeze. |
| FPGA bench (optional, decision Dec 20) | ⏳ | Same RTL on a Digilent Cmod A7-35T after `v0-safe`: a real PC enumerating the USB device, 10BASE-T to a real NIC, logic-analyzer captures decoded by sigrok. |
| Gate-level sim | ✅ pin replay on the `v0-safe` netlist | CI `gl_test` (run [49830924074](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/49830924074)) replays 63,366 model pin cycles on the `v0-safe` gate-level netlist: SPI boot of two engines, UART TX, an SPI-controller transfer and MISO readback, compared pin for pin with the golden model every clock. The simulation is zero-delay, with no SDF back-annotation. The cycle count is derived from `gatelevel_test_results/results.xml` (`sim_time_ns` 1,014,104 at a 16 ns clock, minus 16 reset clocks) and `test/test.py`. Decoding the traces with sigrok on the netlist, and the full firmware suite on the netlist, are planned. |
| GDS and precheck | ✅ for `v0-safe` | **`v0-safe` (annotated tag on `main` 8955d69, 2026-12-16, three days before the Dec 19 gate): the real chip.** 2 engines, SPI host, SRAM macros, pipelined fetch. The CRC bank is a tied-off shell and the line coder is not in the engine yet. CI run [49830924074](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/49830924074): gds, precheck and gl_test green. Setup worst slack at 16.67 ns (60 MHz): slow +1.154 ns, typical +6.805 ns, fast +10.069 ns, TNS 0 in every corner. Hold: +0.699 / +0.345 / +0.127 ns. DRT 0, LVS clean, instance area 1,151,250 µm² (this includes 178,697 µm² of SRAM macros and 597,319 µm² of fill); standard cells 375,234 µm² (28,115 cells), utilisation 36.4 % (45.8 % counting macros; `metrics.json` in the `GDS_logs` artifact of run 49830924074). The GDS is the `tt_submission` artifact of that run (kept until 2027-03-16). Per-corner numbers and how it closed: [`docs/research/spike-results.md`](docs/research/spike-results.md). This is the TT precheck and the TT gate-level test; firmware on the gate-level netlist is not claimed yet. |
| Write-up | 🚧 | Running notebook [`docs/writeup/notebook.md`](docs/writeup/notebook.md); the final write-up is built from it. |

CI on `main` runs the `sw` (full Python suite), `chip`, `coder`, `host`, `formal`, `docs`, `hw` (RTL lint, yosys, lockstep) and `gds` (harden, precheck, gate-level) workflows on every push that touches the paths each one reads, so docs-only pushes skip the chip workflows ([Actions](https://github.com/xiuruichen/Jane-Street-ASIC/actions)). An FPGA bench (Digilent Cmod A7-35T, logic analyzer, USB plug) is optional and not yet committed: no parts are ordered, and the decision is due Dec 20, after `v0-safe`.

## Quick start

Python 3.12+. Run from the repo root. This was run end to end in WSL Ubuntu 24.04.

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -e "sw[dev]"                      # golden model, pasm, tests (pytest, hypothesis)
./scripts/judge_replay.sh                     # one command: model demo, model tests, formal, lockstep build

# 1. assemble a firmware file (UART TX, 115200 baud) and look at it
python -m lyrebird.asm sw/firmware/uart_tx_line.pasm -D BAUD=115200 -o uart_tx.json
python -m lyrebird.asm --disasm uart_tx.json | head

# 2. run it on the cycle-exact chip model, loaded over the SPI host pins, and decode the TX pin
python - <<'PY'
import sys; sys.path.insert(0, "sw/tests")
from fw_helpers import Bench, build            # chip + SPI host driver + pin recorder
from lyrebird.refdec import uart_decode
from lyrebird.trace import write_vcd
prog = build("uart_tx_line.pasm", BAUD=115200)
b = Bench(n=2); b.add_net("tx", lambda b: b.pin(14))
b.load(0, prog, tx_ring=(0, 32)); b.host.start(1)   # IMEM + config over SPI, then run
b.host.tx_push(0, list(b"Hello, Lyrebird!"))
bit = 60e6 / 115200
b.run(16 * 10 * bit + 2000)
print(bytes(v for v, ok in uart_decode(b.rec.changes["tx"], bit, b.host.cycle)))
write_vcd("tx.vcd", b.rec, ["tx"])              # 1 clk drawn as 1 ns
PY

# 3. decode the same waveform with an independent tool (sigrok; 115200 baud * 1e9/60e6 = 1920000)
sigrok-cli -i tx.vcd -I vcd -P uart:rx=tx:baudrate=1920000 -A uart=rx-data
```

Expected: step 2 prints `b'Hello, Lyrebird!'`; step 3 prints one `uart-1: 48 / 65 / 6C ...` line per byte. Run the suite with `cd sw && python -m pytest -q` (add `-m "not slow"` to skip the long rate sweeps).

## Architecture

```mermaid
flowchart LR
  subgraph PINS[Tiny Tapeout pins]
    UI["ui_in[4:0] = P8-P12 in"]
    UIO["uio[7:0] = P0-P7 bidir"]
    UO["uo_out[5:3] = P13-P15 out"]
    SPIP["SPI: ui_in[7:5], uo_out[7]"]
    IRQP["uo_out[6] = IRQ_OUT"]
  end
  HOST["Host MCU (SPI mode 0)"] --> SPIP
  SPIP --> SPI["SPI target + regmap"]
  SPI -->|"IMEM write, cfg, ctrl, FIFO ops"| E0
  SPI --> E1
  SPI -->|"host slot"| DM
  subgraph CORE[Lyrebird core, N engines, baseline N=2]
    subgraph E0[Engine 0]
      IM0[("IMEM 256x32 SRAM")] --> FE0["fetch / ALU / X Y ISR OSR TMR"]
      FE0 --- LC0["line coder TX/RX + CRC A/B + resync divider"]
    end
    subgraph E1[Engine 1]
      IM1[("IMEM 256x32 SRAM")] --> FE1["fetch / ALU / X Y ISR OSR TMR"]
      FE1 --- LC1["line coder TX/RX + CRC A/B + resync divider"]
    end
    DM[("Shared DMEM 512x32, TDM: slot = cycle mod N+1")]
    E0 <-->|"slot 0: TX/RX rings"| DM
    E1 <-->|"slot 1: TX/RX rings"| DM
    E0 -. "rx_dest chaining" .-> E1
    IRQF["8 shared IRQ flags"] --- E0
    IRQF --- E1
  end
  UI --> SYNC["2-flop input sync"]
  UIO --> SYNC
  SYNC --> E0
  SYNC --> E1
  E0 --> MERGE["pin merge: lowest engine with OE wins"]
  E1 --> MERGE
  MERGE --> UIO
  MERGE --> UO
  IRQF --> IRQP
```

- **Engine.** 32-bit instructions: 5-bit op, 5-bit `delay`, 4-bit side-set, 18-bit operand. 17 opcodes (JMP, JTAB, WAIT, IN, OUT, MOV, PUSH/PULL, SET/SETR, ALU, CFG, CRC, IRQ). Every instruction is 1 tick plus `delay`; stalls do not consume `delay`, so timing is statically readable. State: X, Y, ISR, OSR, a 16-bit down-counter, two small FIFOs, 16 logical pins. Details: [`docs/isa.md`](docs/isa.md).
- **Line port.** `OUT LINE` / `IN LINE` move bits through the TX/RX coder; the CRC taps the same stream. This is what removes per-bit instruction counting for NRZI/Manchester/stuffing protocols.
- **Memory.** Each engine owns a 256x32 IMEM macro. One 512x32 DMEM macro is shared by a fixed TDM schedule; the host gets slot N. Per engine and direction, a host-configurable ring gives 20 Mwords/s per engine at N=2, 60 MHz.
- **Host.** An SPI target (mode 0, SCK at most clk/4: 15 MHz is the theoretical maximum and 10 MHz is recommended, see `docs/host.md`) with a register map loads IMEM, configures engines, starts them with a simultaneous mask, single-steps, pushes TX data and pops RX data. Spec: [`docs/host.md`](docs/host.md).
- **Pins.** Fixed map, no crossbar in v1: P0-P7 bidirectional on `uio`, P8-P12 inputs on `ui_in[0..4]`, P13-P15 outputs on `uo_out[3..5]`. UART RX = P11, TX = P14, matching the TT convention.
- **Engine count: 2 baseline.** The H7 test harden (3 real-size engines, area-first flow, [`spike-results.md`](docs/research/spike-results.md) "FP4 harden 7") routed clean (DRT 0, LVS clean) at 378k µm² synthesis and missed the slow corner by 1.734 ns (1.173 ns on the real fetch path). N=3 with the CRC and line coder inside the engine is unproven, so N=2 is the claim and `N_ENGINES` stays a parameter. **Clock:** 60 MHz, closed on the real chip: `v0-safe` has slow-corner setup +1.154 ns at 16.67 ns (run 49830924074). It needed the pipelined fetch (a registered instruction word, ISA v1.3, on `main`): divider 1 is gone, at least 2 clks per tick, so 30 M instructions/s per engine at peak. How it closed is in the write-up, section 5A.

## Why not just PIO? PIO and PRU comparison

| | RP2040 PIO | TI PRU | Lyrebird |
|---|---|---|---|
| Timing model | 1 cycle/instruction plus delay | Single-cycle core (clock and memory-access stalls: to verify) | 1 tick plus `delay`; stalls do not consume `delay` |
| Line coding (NRZI, Manchester, stuffing) | In program code | In program code (to verify) | Hardware, runtime-switchable with `CFG` |
| CRC | Program code | Core: program code (peripheral CRC in some PRU-ICSS parts: to verify) | Hardware, any width and polynomial, 2 host-loaded banks, residue check (`CRC_OK`) |
| Clock recovery | Free-running 16.8 divider | None in the core (to verify) | Divider hard-resyncs on input edges (`resync`) |
| Wait with timeout | No: needs a counter loop | Software loop (to verify) | `WAIT ... timeout`, branches to `alt` at TMR = 0 |
| Packet decisions | Branch on pins, X/Y or OSR state | General-purpose code | `MATCH` (masked compare of newest 16 bits), `JTAB` (table jump on a bit field) |
| Program memory | 32 shared slots per 4-SM block | KB-scale per core (to verify) | 256 words per engine, private SRAM macro |
| Number of engines | 8 on RP2040 (2 blocks x 4) | 2 cores per PRU subsystem (to verify per device) | 2 proven to route; 3 routes at test-harden size but misses the slow corner; 4 ruled out on area |
| Host interface | On-chip bus, FIFOs, DMA | Shared memory with the host CPU (to verify) | SPI target; DMEM rings; engine-to-engine chaining |
| Loops | `.wrap` | Normal branches | `.wrap` equivalent (ISA v1.2) |
| General-purpose compute | Minimal | Full 32-bit core | Minimal: add/sub/and/or/xor, X/Y, no multiplier |

What this buys: a PIO program for USB-style framing spends instructions on stuffing, NRZI and CRC; here the same program is a few `OUT LINE` loops. What it costs: Lyrebird has less general compute than a PRU and fewer engines than the RP2040. Chip numbers are model-level until silicon-realistic RTL exists. A fuller comparison with a worked example is in the [notebook](docs/writeup/notebook.md) (sections 2 and 3).

## Protocols

Only firmware that exists and passes is listed. "Oracle" is what the output was checked against besides the model itself. All runs are on the chip model, through the SPI host path, at 60 MHz.

The program count is a count on the golden model. 23 of the firmware files use the CRC unit or the line coder (`CRC`, `OUT LINE`, `IN LINE`, `CFG CODER_*`): can_ack_node, dali_tx, dmx512_tx, dshot600_tx, ethernet_rx, ethernet_tx, hdlc_tx, ir_rc5_tx, lin_master, midi_tx, modbus_rtu_master, nmea_tx, onewire_ctrl, sent_tx, smbus_pec_tx, spdif_line, uart_i2c_bridge, uart_rs485_tx, uart_rx_line, uart_tx_line, usb_ls_ep0, wiegand_rx and wiegand_tx. These need the full chip (branch `engine-coder`), not `v0-safe`, where the CRC bank is a tied-off shell and the line coder is not in the engine. 13 of them use the CRC unit: can_ack_node, dshot600_tx, ethernet_rx, ethernet_tx, hdlc_tx, modbus_rtu_master, onewire_ctrl, sent_tx, smbus_pec_tx, uart_tx_line, usb_ls_ep0, wiegand_rx and wiegand_tx. Programs that use neither (for example the plain-ISA `uart_tx` and `uart_rx`, `spi_ctrl`, `ws2812_tx`) are the ones the `v0-safe` gate-level test already runs.

| Firmware | Verified | Oracle | Test |
|---|---|---|---|
| [`uart_tx_line.pasm`](sw/firmware/uart_tx_line.pasm) | 8N1 at 115200, 1M, 3M baud, plus 9600; 8E1, 7N2; 256-byte runs | sigrok `uart`, in-repo reference decoder | [`test_fw_uart.py`](sw/tests/test_fw_uart.py) |
| [`uart_rx_line.pasm`](sw/firmware/uart_rx_line.pasm) | Same rates and formats; +/-2% baud mismatch; resync shown load-bearing; framing errors | Reference waveform generator (itself checked by sigrok) | [`test_fw_uart.py`](sw/tests/test_fw_uart.py) |
| [`uart_tx.pasm`](sw/firmware/uart_tx.pasm), [`uart_rx.pasm`](sw/firmware/uart_rx.pasm) | Plain-ISA 1 Mbaud versions, no coder | In-repo decoder | model tests |
| [`spi_ctrl.pasm`](sw/firmware/spi_ctrl.pasm) | Master, modes 0-3, 8 and 32 bit, MSB/LSB first, SCK from clk/6 (10 MHz at divider 2, the hardware minimum) down to 100 kHz | Python SPI target model, sigrok `spi` | [`test_fw_spi.py`](sw/tests/test_fw_spi.py) |
| [`ws2812_tx.pasm`](sw/firmware/ws2812_tx.pasm) | 800 kHz, datasheet timing tolerances, frame latch | sigrok `rgb_led_ws281x` | [`test_fw_ws2812.py`](sw/tests/test_fw_ws2812.py) |
| [`i2c_ctrl.pasm`](sw/firmware/i2c_ctrl.pasm), [`i2c_target.pasm`](sw/firmware/i2c_target.pasm) | Controller and 7-bit target at 100 and 400 kHz, read/write and repeated START | Python target and sigrok for the controller, two-engine open-drain bus for the target | [`test_fw_i2c_target.py`](sw/tests/test_fw_i2c_target.py) |
| [`onewire_ctrl.pasm`](sw/firmware/onewire_ctrl.pasm) | Reset/presence, read/write, READ ROM CRC | Python slave and sigrok | [`test_fw_onewire.py`](sw/tests/test_fw_onewire.py) |
| [`usb_ls_ep0.pasm`](sw/firmware/usb_ls_ep0.pasm) | 1.5 Mbit/s endpoint-zero SETUP, IN and status OUT, host-assisted control transfers | Reference USB host stimulus, exact waveform comparison and sigrok USB decoders | [`test_fw_usb_ls.py`](sw/tests/test_fw_usb_ls.py) |
| [`ethernet_tx.pasm`](sw/firmware/ethernet_tx.pasm) | 10 Mbit/s Manchester TX, on-chip FCS, normal link pulses | Differential pin decoder, CRC32 and UDP pcap checked with Scapy | [`test_fw_ethernet.py`](sw/tests/test_fw_ethernet.py) |
| [`can_tx.pasm`](sw/firmware/can_tx.pasm) | 500 kbit/s base-format TX, arbitration loss and ACK readback | Transceiver model, independent destuff and CRC check | [`test_fw_can.py`](sw/tests/test_fw_can.py) |
| [`ps2_rx.pasm`](sw/firmware/ps2_rx.pasm), [`jtag_ctrl.pasm`](sw/firmware/jtag_ctrl.pasm), [`swd_ctrl.pasm`](sw/firmware/swd_ctrl.pasm) | PS/2 receive, JTAG TAP scan, SWD read/write/turnaround | Pin-level peripheral models | [Protocol matrix](docs/protocols.md) |

**Throughput ceilings with the pipelined fetch** (divider 1 no longer exists; source: [`docs/protocols.md`](docs/protocols.md) "Tests that need divider 1" and [`docs/usb.md`](docs/usb.md)):

| Program | At divider 1 (gone) | At divider 2 (`v0-safe`) |
|---|---|---|
| `spi_ctrl` SCK | 15 MHz (clk/4) | 10 MHz (clk/6) |
| `spi_target` SCK | 7.5 MHz (h = 4) | 5 MHz (h = 6; h = 5 fails) |
| `pdm_tx` PDM clock | 2.4 MHz | 1.2 MHz |
| `freq_counter` input | exact up to 10 MHz | exact up to 5 MHz (tested at 1 and 2.5 MHz) |
| `usb_ls_ep0` worst-case handshake turnaround | not applicable | 198 clks, 2.55 bit times of margin to the 300-clk limit |
| Host SPI interface (RTL block, not engine firmware) | clk/4 | clk/4, unchanged |

Full-speed USB and the post-freeze protocol challenge remain planned. Decoding the firmware traces on the gate-level netlist is planned.

## Verification strategy

The same AI team wrote the model and will write the RTL, so correctness cannot rest on the model alone. The layers, with what is real today:

| Layer | State | Numbers |
|---|---|---|
| Executable spec: the Python model is the ISA's normative text; `docs/isa.md` says where they differ | ✅ | 2,117 collected, 2,113 passed, 0 skipped, 4 xfailed, 91 deselected at `49d5fef`, CI run 49893193685 |
| Hypothesis property tests on model, assembler, CRC, divider, coder | ✅ | 29 properties, all pass, no model bugs found (commit `5186efc`) |
| Non-interference property: engine k's timing and pins do not depend on other engines or the host, *except* through declared shared resources (pins it reads, including the output-pin loopback on P13-P15; IRQ flags; DMEM rings and chaining). The slot schedule itself is independent. | ✅ on the model | Evidence about the model, not the RTL |
| Independent oracles: sigrok decoders (uart, spi, rgb_led_ws281x), `crcmod` for CRC, in-repo reference decoders | ✅ | See [Protocols](#protocols) |
| Assembler round trip: assemble, disassemble, re-assemble to identical words | ✅ | `test_asm_roundtrip.py`, `test_prop_isa_asm.py` |
| Cycle-by-cycle lockstep RTL vs. model: Verilator process driven by Hypothesis, shrinks to a minimal pasm program plus VCD excerpt on mismatch | ✅ for implemented ops | Derandomized in CI; every RTL/model mismatch found is logged in the notebook (§6) with root cause and which side was wrong |
| Mutation testing: scripted and generated RTL mutants must each be killed by the lockstep or a unit bench | 🚧 | Exhaustive generated campaign on seven modules (crc_core, crc_reg, crc_actmux, line_tx, line_rx, shifter, fetch): CI run [49595971735](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/49595971735) (RTL identical to `main` 5bf1b2e): **1,790 of 1,881 valid mutants killed (95.2% raw)**. All 91 survivors are classified: 82 proven equivalent unconditionally, 1 under an enforced contract, 8 under contracts that stay pending until the line coder and CRC are wired into the engine; 0 unclassified. Plus 22 hand-planted engine mutants (`scripts/mutate.py`), all killed (22 of 22, CI run [49893283065](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/49893283065), `49d5fef`). **Not covered yet:** the engine, host logic, FIFOs and rings. The small-module run 49708191223 (`5bf1b2e`) failed its gate: 1,746 of 1,973 valid mutants killed (88.5% raw), 227 unclassified; classification is in progress on branch `mutation4` (run 49886633265, queued at last check). The scheduled run [49819233671](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/49819233671) (`3eb9da5`, green) repeats the 1,790 of 1,881 result of 49595971735. The scheduled nightly on `d3e420a` (run 49670719909) failed its gate with 17 unclassified survivors on the older sampled configuration; the exhaustive run above is the current status. Table: [`docs/verification/mutations.md`](docs/verification/mutations.md) |
| Formal with SymbiYosys: 1+delay retire timing, FIFO/ring count invariants, CS_n abort has no side effect, flops defined after reset, and the non-interference miter (same scope as above; for ring programs, slot-schedule independence instead) | 🚧 | Proven for the engine: retire timing, FIFO invariants, reset, non-interference. Open: CS_n abort, ring programs, chip level |
| Gate-level simulation of every harden; protocols decoded by sigrok on the GL netlist | 🚧 | `v0-safe`: the 63,366-cycle pin replay passes (Gate-level sim row). sigrok decodes on the netlist are not done |
| Random-init (`--x-initial unique`) runs, Verilator coverage | ⏳ planned | |

## Engineering log and negative results

Full detail in [`docs/writeup/notebook.md`](docs/writeup/notebook.md) and [`docs/research/spike-results.md`](docs/research/spike-results.md). Short version:

- **Routing, not area, set the engine count.** With four macros and three skeleton engines, stdcell density was 63% of free area (the estimate said 57-62%), but detailed routing never closed. The TT flow routes on Metal2-Metal4 only, so Metal3 is the only horizontal signal layer; it ran at 95-100% of derated capacity in three floorplans and ended pass 0 with 83,000-139,000 violations. Tiny logic with the same four macros closes with 0 violations, so macros and power grid are not the cause. Removing a global OR-fold from the test harness cut Metal3 demand 30%, a reminder that harness structure matters. Follow-up spike FP3: a leaner engine (one shared right-only shifter, 2-deep FIFOs), a bay floorplan with routing blockages, global-route derating 0.15 and post-route repair took two engines from 1,941 DRC errors to **0, LVS clean**. Routing signals on Metal1 also cleared DRC but broke LVS (a clock-to-supply short), so it is not used. A 3-4 engine attempt with an area-first, lower-density flow is in progress.
- **IR drop report is off, on purpose.** With `RUN_IRDROP_REPORT` on, the PDN check fails (PSM-0043 shorted VPWR at the SRAM macro, then PSM-0069). The unmodified upstream TT SRAM example fails identically on LibreLane 3.1.0rc1 and passes on 3.1.0.dev4, where our design shows a worst VPWR drop of 1.2e-4 V. So we treat it as a flow-version issue, keep the report off, and use LVS plus precheck as the gate. This is weak evidence, not signoff. Question for TT: [`docs/research/ir-drop-question.md`](docs/research/ir-drop-question.md) (not yet posted).
- **Hardcaml spike, then SystemVerilog.** The first plan used Hardcaml. The spike passed the gate (stub hardened, precheck and GL green; fetch-path slack 5.716 ns at 14 ns, slow corner). The PM then moved the RTL to SystemVerilog for schedule reliability, per-module area and congestion attribution after flattening, and because the floorplan work was already Verilog. The Hardcaml stub stays in history.
- **Timing was thin, and is closed on `v0-safe`.** The two-engine skeleton met 60 MHz by 0.03 ns. The first real-chip hardens missed the slow corner by 3.1 ns, then 3.79 ns with the pipelined fetch alone. Four changes closed it to +1.154 ns: the pipelined fetch, a 5.0 ns resizer setup margin (its estimated parasitics ran about 4.9 ns optimistic against signoff extraction), four kept copies of the exec flag, and `GRT_ADJUSTMENT` 0.14. Cost: divider 1 is gone. Write-up section 5A, `docs/research/spike-results.md`.
- **Review findings that changed the design** ([`docs/process/judge-log.md`](docs/process/judge-log.md)): MATCH looked at the oldest bits (broken for LSB-first streams); 15-bit `SET` could not load a 1200-baud divider; a USB-named SE0 bit was replaced by a generic queued line force; the shared CRC register lost bits on bank switch.

## Rulings and known limitations

### Centred RESYNC (ruling 2026-12-12, on `main` in the model and `docs/isa.md`, commit `5063645`)
The divider accumulator on a resync clk is now `(period >> 1) + 128` for `period > 256` (it was `period // 2`). Reason: at the 10BASE-T period of 3 clks the old rule ticked 2 clks after an edge. A transmitter fast by 100 ppm then shows 2-clk slots, the next edge falls on the tick clk, a resync clk never ticks, and the slot is lost. Measured on the model, every CFG RESYNC user, both rules, table in [`docs/protocols.md`](docs/protocols.md) ("RESYNC rule change, measured bands"):
- `ethernet_rx` at period 3: from -50 ppm to +150,000 ppm (a fast transmitter at -100 ppm fails) to -150,000 ppm to +150,000 ppm.
- `uart_rx_line` at odd periods becomes symmetric (-5.0 % to +5.5 % at every period tested) where it was skewed (P = 5: -2.0 % to +7.5 %). The worse side improves at every period. The slow side shrinks by 0.5 to 2.0 points at odd periods; we accept that. The +-4 % spec now holds at every period.
- Even periods, USB, CAN and the UART-I2C bridge are unchanged. `ethernet_rx` at DIV 5 and DIV 7 is unchanged. Sign: + means a slow transmitter.
- The RTL has no resync yet, so the rule is a spec that the RTL must implement. It is not RTL-verified.

### Manchester hunting limitation (known, pinned by 4 strict xfails)
The RX coder takes the first non-idle slot as the first half of a bit. Every 10BASE-T preamble starts with a 1, so an intact frame aligns. If the receive path eats an odd number of leading preamble bits, or the pair polarity is reversed, the first slot is the second half of a bit and the frame yields no bits. An even number of lost bits works. The tests are in [`test_fw_ethernet_rx.py`](sw/tests/test_fw_ethernet_rx.py): three odd-loss cases and one reversed-polarity case, all `xfail(strict=True)`, so CI fails the day the limitation disappears. Ruling: the hardware fix (the first edge after idle is a mid-bit edge) comes after the engine timing work; no firmware workaround is built.

### Decided or in progress, not on main
| Item | Status | Where |
|---|---|---|
| CRC and line coder wired into the engine | in progress | branch `engine-coder`; the blocks exist on `main` as separate modules, lockstep-tested alone |
| Serial CRC absorption, 1 bit per clk | decided; model change and tests in progress | branch `engine-coder` |
| CRC bank B limited to widths 1 to 16 | decided; implemented on the branch, not in `main`'s `docs/isa.md` | branch `engine-coder` |

### Known limitations
- **IR drop figure is unknown.** The PDN connectivity check (PSM-0038, PSM-0039, PSM-0069) fails on the SRAM macro rails even though LVS matches the powered netlist (28,122 devices, 28,121 nets), so the `RUN_IRDROP_REPORT` step is off and we have no worst-case drop number. The warnings are a tool artefact, see "IR drop" in [`docs/research/spike-results.md`](docs/research/spike-results.md).
- The real chip (`v0-safe`) has no CRC unit or line coder inside the engine yet: they are separate blocks. Every protocol result is on the model, not on the chip.
- The RTL on `main` is not the full engine: the line coder and CRC are separate blocks, not yet wired into it.
- Gate-level evidence is the 63,366-cycle pin replay on the `v0-safe` netlist (zero-delay, no SDF). The full firmware suite and sigrok decodes on the netlist are not run.
- Formal covers the engine, not the chip. Mutation covers seven modules, not the engine.
- The 10BASE-T receive limits above. Ethernet transmit is digital-level only.
- No hardware. The FPGA bench is optional and not built.

## How this was built: AI-assisted process

Everything in this repo, code and documents, was written with AI assistance. The human (PM) sets goals and takes gate decisions.

- **Roles.** Claude Opus plans, advises and acts as an independent judge. Claude Sonnet implements and reviews. One agent works a task at a time by default; parallel agents only for independent spikes, never two hardens at once.
- **Per-task loop.** Implement, one short Sonnet review, fix findings, commit, push. Small green fixes are not re-reviewed. Reviews so far (P2, P4+P5, P6a/b, ISA v1.1, P7a/b/c, P8) produced fix rounds; example: P7b found 3 important issues. A total finding count has not been tallied.
- **Judge reviews.** At each milestone an Opus reviewer scores the repo as a competition judge against the published criteria. Four done; the log lists the scores and what we changed because of them. Review 3 scored verification 3/10 and named a missing lockstep harness and formal as the top gaps (both now built or under way); review 4 (verification 4/10) pulled formal forward to now and set a Dec 24 date for the line coder and CRC in RTL.
- **Risk register.** [`docs/process/risk-register.md`](docs/process/risk-register.md): 16 risks with trigger dates and named fallbacks. Biggest: engine logic not routing (R1), 60 MHz slow-corner timing (R2), model and RTL both wrong because the same AI wrote them (R4).
- **Independence measures** for R4: sigrok and crcmod as oracles, property tests, formal, and an outsider-chosen post-freeze protocol.
- **Disclosure.** [`docs/process/ai-tools.md`](docs/process/ai-tools.md) lists the AI tools and model families used, what each wrote, and the controls on AI-written code.
- **People.** The PM (xiuruichen) sets goals and takes gate decisions; Max Sun contributed protocol firmware (USB endpoint zero, 10BASE-T TX, CAN, I2C target, PS/2, JTAG, SWD).
- **Numbers.** 4 judge reviews, 2,117 tests collected, 29 property tests, lockstep co-sim with planted-bug checks.

## Repo map

```
docs/isa.md              binding ISA, engine, chip and DMEM spec
docs/host.md             pin map, SPI host, register map, host timing
docs/pasm.md             assembler reference
docs/env.md              pinned toolchain versions
docs/writeup/            running write-up notebook
docs/research/           competition notes, spike results, IR-drop question
docs/process/            judge log and rubric, risk register
docs/superpowers/        design spec and implementation plans
sw/lyrebird/             golden model, chip model, pasm, host driver, decoders
sw/firmware/             protocol firmware (.pasm)
sw/tests/                unit, property and firmware tests
rtl/                     SystemVerilog chip (engine, shifter, pin merge; generated isa_pkg.sv)
test/lockstep/           Verilator + Hypothesis lockstep harness vs. the model
hw/                      Hardcaml spike stub and engine-area skeleton (spike code)
src/, info.yaml          Tiny Tapeout project; src/ is a copy of rtl/ made by scripts/sync_tt_src.sh
test/                    cocotb RTL and gate-level testbench
scripts/                 env, area-budget, STA, mutation and judge-replay helpers
.github/workflows/       test, docs, hw, gds (precheck + GL), fpga (disabled)
```

## Reproducing the GDS

CI does it on every push that touches the chip, test or flow files (path filter): the `gds` workflow runs the Tiny Tapeout flow (`tt-gds-action`, LibreLane 3.1.0rc1, PDK `ihp-sg13cmos5l`), then precheck and gate-level test. Locally (WSL2 Ubuntu 24.04, inside the Linux filesystem, Docker running):

```sh
. scripts/env.sh                                  # PDK_ROOT, PDK, tool PATH
. ~/ttsetup/venv/bin/activate
./tt/tt_tool.py --pdk $PDK --create-user-config
./tt/tt_tool.py --pdk $PDK --harden               # the tt-support-tools flow, as in CI
```

Pinned versions (full table in [`docs/env.md`](docs/env.md)): LibreLane 3.1.0rc1 (Docker image `ghcr.io/librelane/librelane:3.1.0rc1`), tt-support-tools `213aaa9`, PDK `e73adb40`, yosys 0.71, Verilator 5.055, iverilog 13.0, sigrok-cli 0.7.2, Python 3.12. `scripts/check_env.sh` prints and checks them. `src/` is a copy of `rtl/` (`scripts/sync_tt_src.sh` makes it, and the `gds` workflow runs it), so a local harden reproduces the `v0-safe` chip. `./tt/tt_tool.py` comes from the pinned tt-support-tools checkout, not from this repository. For a short local replay of the model, formal and lockstep evidence, see [`docs/judge-replay.md`](docs/judge-replay.md).

## Roadmap and key dates

This section is the single source of truth for what happens next. The detailed task plan is [`docs/superpowers/plans/2026-12-10-phase2-rtl.md`](docs/superpowers/plans/2026-12-10-phase2-rtl.md); risks are in [`docs/process/risk-register.md`](docs/process/risk-register.md).

### Priorities, in order

Nothing lower on this list may delay anything higher.

1. **A real chip through precheck and the gate-level suite.** Done for the TT precheck and gate-level test: `v0-safe`, Dec 16 (run 49830924074). Next: CRC and line coder inside the chip, firmware on the gate-level netlist, final GDS before Jan 12.
2. **Low-speed USB device enumeration**, first on the gate-level netlist, then against a real PC on the FPGA bench. Independent oracles: sigrok USB decoders and a host stack we did not write.
3. **10BASE-T transmit:** a UDP frame with an on-chip CRC-32, decoded by Wireshark/Scapy; then a real NIC on the FPGA bench.
4. **Formal (SymbiYosys):** every instruction retires in 1 + `delay` ticks for any program; a non-interference miter (host traffic cannot change an engine's timing); FIFO/ring safety; defined state after reset; netlist equivalent to RTL.
5. **Post-freeze challenge:** after `rtl-freeze`, outsiders pick protocols. We commit their pick with a timestamp and the GDS hash, then implement it as firmware on the frozen chip.
6. **Write-up**, then a short demo video, then a browser playground (the model and `pasm` in Pyodide).

### Measurable targets for submission

| Axis | Target |
|---|---|
| Engines | 2 engines at 60 MHz, pipelined fetch: at least 2 clks per tick, 30 M instructions/s per engine at peak (N=2 decided from measured area, Dec 11) |
| Protocol programs | 125 or more distinct protocols (60 families today: 56 protocols and 4 signal utilities, in 102 programs), every one checked by an independent oracle (sigrok, Scapy, third-party models) |
| Formal | 200 or more SymbiYosys tasks, including any-program timing and the non-interference miter |
| Mutation testing | 2,500 or more generated RTL mutants; every mutant that can change behaviour killed, every survivor proven equivalent; raw kill rate reported next to it |
| Real hardware | USB enumeration and 10BASE-T on the FPGA bench, every program compared against the model |
| Post-freeze | Protocols chosen by outsiders after the freeze, sealed with a hash, all implemented on the frozen chip |
| Presentation | Write-up, browser playground, GDS viewer, one-command judge replay (`./scripts/judge_replay.sh`; the GDS, precheck and gate-level evidence are CI artifacts of run 49830924074) |

### Schedule

| Date | Milestone |
|---|---|
| Dec 10 | Golden model v1.1 (`model-v1.1`), lockstep harness, engine core part 1 (R3) — done |
| Dec 11 - 18 | R4 done; R5/R6 chip top: wire the SPI host and regmap, line coder, CRC and DMEM rings into the chip; protocol breadth; first real-engine harden (`v0-safe`) |
| Dec 16 | **`v0-safe` DONE, three days early:** real chip (2 engines, SPI host, SRAM macros), pipelined fetch, setup +1.154 ns slow at 16.67 ns, DRT 0, LVS clean, precheck and gl_test green (run 49830924074). Engine count frozen at 2. Not in it: CRC and line coder inside the engine |
| Dec 20 - Jan 3 | Line coder, CRC and rings in the chip and in lockstep; chip-level formal; FPGA bench bring-up if a board is bought; second harden at the target clock |
| Jan 4 - 11 | USB and 10BASE-T on the GL netlist and FPGA; timing and area closure; full GL suite |
| Jan 12 | RTL freeze (`rtl-freeze` tag), then the outsider-chosen post-freeze protocols |
| Jan 13 - 17 | Write-up, video, playground, final GDS, dry-run submission; submit by Jan 17 |
| Jan 18 | Deadline, 11:59pm AoE |
| early Feb / Mar 2027 | Winners announced / CMOS5L shuttle (per the competition post) |

**Cut order if behind:** full-speed USB, Ethernet receive, CAN/JTAG/SWD breadth, playground, video. Never cut: the model with lockstep co-sim, the formal core, the gate-level suite, the post-freeze protocols, the write-up, or a clean GDS.

### Team and work lanes

Several people and agents push to `main`, so each area has one owner at a time:

| Lane | Paths | Owner |
|---|---|---|
| RTL and lockstep | `rtl/`, `test/lockstep/`, `sw/lyrebird/{engine,engine_ops,chip,fuzz,gen_hw}.py`, `.github/workflows/hw.yaml` | RTL task in progress (one at a time) |
| Protocol firmware | `sw/firmware/`, `sw/tests/test_fw_*.py`, `sw/tests/fw_models.py`, `docs/protocols.md` | Firmware contributors (Max Sun, protocol agent) |
| Physical design | `src/`, `info.yaml`, floorplan spikes | Harden task (never two hardens at once) |
| Docs and process | `README.md`, `docs/writeup/`, `docs/process/`, plans | Principal engineer (Claude) |

Rules: branch from a fresh `main`; keep a PR inside one lane; changing the ISA or the model's semantics needs an `isa.md` changelog entry first.

## License

Apache-2.0, see [`LICENSE`](LICENSE).
