# Answers for the submission form

Copy each block into the form. Every answer with a limit has at most 100 words; `python scripts/check_form.py` counts them, with a link as one word.

**Before pasting,** replace `TAG` with the submission tag and `RUN` with the number of the `gds` run on that tag. Both exist only after the last commit, so this file cannot contain them.

## Only the project lead can answer

| Question | What is needed |
|---|---|
| Credit | The name or pseudonym for the project lead, and whether Max Sun wants to be named |
| Licence | Max Sun's confirmation that the contributed firmware is under Apache-2.0 |
| Blog feature, small fixes in March 2027, contact about opportunities | Your choice. Names and e-mail addresses for the opportunities question go into the form only, never into this file |
| Tiny Tapeout terms | Read them and agree yourself |

## What's your project called?

> Lyrebird

## What's the URL of your public GitHub repo?

> https://github.com/xiuruichen/Jane-Street-ASIC

## Which commit SHA or release tag should we judge?

> TAG

## Did the Tiny Tapeout flow and the hosted ttihp27a precheck pass on the exact GDS you're submitting?

> Yes, built on GitHub Actions

## Link to the passing GitHub Actions run for the submitted version

> https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/RUN

## Did you change anything in the flow that we or Tiny Tapeout should know about?

> Yes. Full list: https://github.com/xiuruichen/Jane-Street-ASIC/blob/TAG/docs/flow-changes.md
>
> 1. SRAM power: a plugin based on Ken Pettit's work connects the three SRAM macros. ERROR_ON_PDN_VIOLATIONS and ERROR_ON_ILLEGAL_OVERLAPS are 0. The 318 power-grid and 140 overlap reports all lie at or between the power pins of the SRAM macros; the list explains them. LVS is clean.
>
> 2. Magic DRC and the flow's voltage-drop report are off. The precheck covers DRC, and we ran voltage drop separately.
>
> 3. Timing: 60 MHz, no custom SDC. Larger repair margins, fitted wire capacitance for estimates, and a fanout default of 32 in copies of the cell timing files.
>
> 4. Remaining warnings: 112 slew violations in the slow corner, 3 each in the typical and fast corners, and one 2% capacitance violation on an SRAM output in the fast corner. Setup and hold are met in every corner.
>
> 5. LibreLane 3.1.0, through the ttihp27a reference of tt-gds-action. The list gives the resolved versions.

## Which open-source licenses cover your design and documentation?

> Apache-2.0 for the hardware, software and documentation. The only exception: 31 public-domain signal recordings used by tests.
>
> Licence: https://github.com/xiuruichen/Jane-Street-ASIC/blob/TAG/LICENSE
>
> Third-party material (Apache-2.0 or public domain): https://github.com/xiuruichen/Jane-Street-ASIC/blob/TAG/docs/third-party.md

## If selected, could you help with any small, non-functional fixes needed for the March 2027 shuttle?

Suggested: **Yes**, if you are available in March.

## What does your chip do, and what makes it unique? (max 100 words)

<!-- limit 100 -->
> Lyrebird runs serial protocols as firmware on two small, clock-exact engines. Work that PIO does in program code is programmable hardware here, and no protocol owns it: line coding, CRC with any polynomial, clock recovery and packet matching. One instruction can send 32 Manchester bits and update the CRC.
>
> Its signature: load a new protocol into one engine while the other keeps running, and no edge of the other moves. We proved this on the RTL of the whole chip, for every program that follows our published rules. Watch it: https://xiuruichen.github.io/Jane-Street-ASIC/live.html
>
> 120 programs in 74 families, 60 MHz.

## Which protocols have you demonstrated? (max 100 words)

<!-- limit 100 -->
> 120 programs in 74 families, in simulation: UART, SPI controller (modes 0-3) and target (0, 3), I2C controller and target (100/400 kHz), 1-Wire, low-speed USB device, 10BASE-T, CAN, JTAG, SWD, FlexRay transmit, SD commands, MIL-STD-1553 transmit and more. Limits of each: https://github.com/xiuruichen/Jane-Street-ASIC/blob/TAG/docs/protocols.md
>
> Chip: bit timing, line coding, sampling, handshakes, usually CRC. Host: loads programs over SPI, supplies data, runs higher layers such as USB descriptors.
>
> Try one: `python examples/new-protocol/run.py` loads example.pasm over the simulated SPI pins and checks the wire. Change the protocol in both files; the guide's table shows where. The RTL stays unchanged. Guide: https://github.com/xiuruichen/Jane-Street-ASIC/tree/TAG/examples/new-protocol
>
> No installation: https://xiuruichen.github.io/Jane-Street-ASIC/playground.html

## Which 2-3 capabilities are you most proud of? (max 100 words)

<!-- limit 100 -->
> 1. Unplanned protocols. AI authors wrote firmware without seeing tests. Sixteen real: fifteen passed first try. Thirty-two invented: first score 23; one bench fault caused all fails; corrected afterwards, all pass. https://github.com/xiuruichen/Jane-Street-ASIC/blob/TAG/docs/writeup/lyrebird.md#2-protocols-it-was-not-designed-for
>
> 2. Live reload. Five protocols swapped beside 48 kHz audio; no audio edge moved, on model, RTL or gates. https://github.com/xiuruichen/Jane-Street-ASIC/blob/TAG/sw/tests/test_fw_live_swap.py
>
> 3. Firmware on the finished layout. All 127 program files run on its gates; 672 million clocks match the model on every pin. https://github.com/xiuruichen/Jane-Street-ASIC/blob/TAG/docs/verification/gate-level.md
>
> Conditions: simulation at 60 MHz; the replay has no gate delays, but three programs also ran with extracted ones. Untested: silicon, FPGA, live devices.

## How did you verify your design? (max 100 words)

<!-- limit 100 -->
> Outside tools such as sigrok and Scapy help check 97 of 120 programs; 31 recordings of real devices go into the pins. Random programs compare model and RTL every clock.
>
> Unusual:
>
> - Two solvers prove the final routed netlist equivalent to the RTL.
> - Firmware tests replay on that netlist, pin for pin.
> - Another proof: whole-chip engine isolation for any number of clocks, under our published rules.
> - We test the tests: 3,229 of 3,474 generated RTL changes are caught, 36 only after we added checks; we classified 245 as having no effect.
>
> Rerun (Linux, two minutes): `./scripts/judge_replay.sh`. Setup: https://github.com/xiuruichen/Jane-Street-ASIC/blob/TAG/docs/judge-replay.md

## If you used AI tools, how did you convince yourself of the design's correctness and consistency with the spec? (max 100 words)

<!-- limit 100 -->
> AI wrote both the model and the RTL, so their agreement proves little. We therefore relied on evidence that does not come from the model:
>
> - sigrok, Scapy and other tools decode the waveforms.
> - Recordings of real devices exposed receiver bugs that our generated signals had missed.
> - Solvers prove instruction timing and, under our published rules, engine isolation.
> - Thousands of deliberate RTL changes test the tests.
>
> One bug sat in specification, model and RTL alike; a sweep of clock error found it. For 23 programs only our own reading of the specification exists. No hardware test yet. Details: https://github.com/xiuruichen/Jane-Street-ASIC/blob/TAG/docs/verification/findings.md

## Where can we read about your design?

> Start here, the write-up (architecture, verification, layout, limits): https://github.com/xiuruichen/Jane-Street-ASIC/blob/TAG/docs/writeup/lyrebird.md
>
> One page: https://github.com/xiuruichen/Jane-Street-ASIC/blob/TAG/docs/summary.md
>
> Instruction set and encoding: https://github.com/xiuruichen/Jane-Street-ASIC/blob/TAG/docs/isa.md
>
> Assembler: https://github.com/xiuruichen/Jane-Street-ASIC/blob/TAG/docs/pasm.md
>
> Host interface and loading: https://github.com/xiuruichen/Jane-Street-ASIC/blob/TAG/docs/host.md
>
> Unusual techniques: the isolation proof, https://github.com/xiuruichen/Jane-Street-ASIC/blob/TAG/docs/verification/formal.md, and fitting the wire capacitance that the process files leave out, https://github.com/xiuruichen/Jane-Street-ASIC/blob/TAG/docs/research/rc-correlation.md
>
> One-minute film: https://xiuruichen.github.io/Jane-Street-ASIC/lyrebird.mp4

## May Jane Street feature your project and link to your public repo on our blog, even if you don't win?

Suggested: **Yes**. Credit line, once everyone named has agreed:

> [name or pseudonym of the project lead], with protocol firmware by [Max Sun, or the pseudonym Max prefers]

## Would anyone on your team like to hear about opportunities at Jane Street?

Fill in the form only: one person per line, `Name – email`.

## Comments: Anything else we need to know?

> If you have only two minutes: watch https://xiuruichen.github.io/Jane-Street-ASIC/live.html, then follow the guide in examples/new-protocol to change a protocol and run it.
>
> The failures we learned most from are in https://github.com/xiuruichen/Jane-Street-ASIC/blob/TAG/docs/verification/findings.md. Known limits are in section 8 of the write-up.
>
> The project was called Polyglot until December 10, 2026; old tags and dated records keep that name.

## Do you agree to the Tiny Tapeout terms?

Read https://tinytapeout.com/terms/ and tick it yourself. If selected, the design must be submitted to the March 2027 shuttle by Tiny Tapeout's own deadline, which is not extended.
