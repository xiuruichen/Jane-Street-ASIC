# Results of the blind round

Scored on 2026-12-24. The [rules](README.md) were pushed before the draw, the [hashes of the tests](judges.sha256) before the firmware, and the [hashes of the firmware](try1.sha256) before scoring.

**15 of the 16 protocols passed on the first try against the sealed tests.** The sealed test failed the 16th, EM4305. That test had a fault, described below. The same EM4305 files, unchanged, pass the corrected test. No firmware was repaired, and no hardware, assembler or model change was needed.

| Stratum | Drawn | Passed the sealed test, first try | Failed the sealed test |
|---|---|---|---|
| wire: signalling new to us | 8 | 7 | 1 (EM4305, passes the corrected test) |
| device: command set new to us | 8 | 8 | 0 |

"Passed" means all of this, for one chip load: sigrok reads back the expected content of at least three different transactions, the pin trace meets the timing limits that the sheet takes from the specification, and all 24 pins of the RTL equal the model on every clock. We then replayed the same runs on the gate-level netlist of `v5-closes`, and later on that of `v6-closes`, the build we submit ([run 51684385149](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51684385149)). All 16 match on both.

## Wire protocols

| Protocol | What the chip does | Instructions | Transactions | Clocks | Sealed test |
|---|---|---|---|---|---|
| Seven-segment | drives a display directly, 8 pins | 9 | 3 | 39,340 | pass |
| DSI (Tridonic) | sends lighting frames, 1,200 baud Manchester | 11 | 3 | 4,971,970 | pass |
| Morse | keys text on one pin | 9 | 3 | 934,918 | pass |
| EM4305 | writes and reads a 125 kHz tag through an EM4095 front end | 34 | 3 | 4,522,586 | **fail**, see below |
| SDA 2506 | reads, writes and erases an EEPROM on 3 lines | 36 | 5 | 1,949,388 | pass |
| AUD (Renesas SH) | plays the traced processor: branch trace | 13 + 8 | 8 | 36,644 | pass |
| AC'97 | plays the audio controller, locked to the codec's bit clock | 26 + 46 | 4 | 65,540 | pass |
| ST7735 | drives a display controller, 4-line serial | 14 | 5 | 7,226,940 | pass |

## Device command sets

| Protocol | What the chip does | Instructions | Transactions | Clocks | Sealed test |
|---|---|---|---|---|---|
| DS2433 (ds243x) | writes and reads a 1-Wire EEPROM | 33 | 5 | 2,615,398 | pass |
| Arm TPIU | sends formatted trace frames over a UART | 8 | 3 | 63,056 | pass |
| STM32 JTAG | drives a debug port with two TAPs in series | 9 | 13 | 120,026 | pass |
| MRF24J40 | reads and writes an 802.15.4 radio over SPI | 14 | 12 | 52,818 | pass |
| MIPS EJTAG | serves a processor's memory accesses over JTAG | 9 | 12 | 156,334 | pass |
| DS2408 | drives a 1-Wire port expander | 33 | 5 | 1,414,752 | pass |
| PCA9571 | drives an I2C port expander at 1 MHz | 24 | 7 | 65,198 | pass |
| RFM12 | controls an FSK radio over SPI | 14 | 11 | 49,906 | pass |

"13 + 8" means one program on each engine. In the device group much of the work is in the Python host adapter: the program there is a bus engine, and three pairs of protocols share a bus. The wire group is the harder test.

## The EM4305 failure

The sealed test checks the frames twice: directly on the pin (every edge, bit, parity and gap), and through sigrok. The submission passed all direct checks and the tag answered it. The sigrok step then read 127 bits where 126 were expected.

- **Cause.** The decoder takes the steady carrier before the first field stop for a `1` bit when it lasts from 32 to 300 carrier periods. The submission waits about 50. The test's own reference waveform waits 4, so its self-test never met the case.
- **Proof without the firmware.** The sealed test accepts its own reference waveform with 4, 31, 301 or 1,000 periods in front of it, and rejects the same waveform with 33, 50, 150 or 299.
- **Clause.** Neither the application note AN604010 ("Steps to transmit an RF command", steps 1 and 2) nor the request sheet limits how long the field is on before the first command. The note even suggests starting the first stop while the tag is already sending, which takes longer. The sheet asks only for a steady low level until then, which the submission gives.
- **Correction (rule 6, the only one of this round).** The view that goes to sigrok now starts 4 periods before the first field stop. Everything after that point is unchanged. A new check rejects any earlier pulse, so nothing is hidden. The corrected test still rejects every planted fault. See the [sealed test](tests/em4305/judge.py) and the [corrected one](tests-corrected/em4305/judge.py).

We count this as a failure of the sealed test in the headline, because we found the fault only after seeing the result.

## How blind was the author?

The author was one Claude Opus 5.6 session in a folder that held only the kit and the sheets. It wrote all 16 submissions in 35 minutes and never saw a verdict. We searched its complete command log:

- 30 shell commands, 20 file reads and 5 web fetches. None touched the tests, a sigrok decoder or this repository's firmware. The kit's hashes were unchanged afterwards.
- It tried to download public data sheets and opened three (ST7735S, MRF24J40, RFM12). For the others it used the request sheet and what it knew.
- **One leak, without protocol content.** The tool loaded the index of the project's memory notes by itself: a few one-line notes on how to work (keep the README current, keep going). The author reported this. It did not open the notes.

The author also listed its doubts. Two could matter to a real device. In AC'97 the first SYNC pulse is already high when `setup` returns. In TPIU the sheet contradicts itself on one auxiliary bit, and the author picked the reading that keeps the data intact.

## What this does not show

- Author and judge are the same AI model. A shared misreading of a specification can pass. The sigrok decoders are the independent part.
- The model may know these protocols from training. Blind means that neither the chip nor our firmware was written with them in view.
- Everything runs in simulation, against device models that the judge wrote from the data sheets.

## Repeat it

The [tests](tests/), the [submissions](submissions/) and the corrected test are here, byte for byte. The workflow [`blind-round`](../../../.github/workflows/blind-round.yaml) checks the hashes, repeats all 16 on the RTL and on the netlist, and fails if a verdict differs from this page ([run 51651953339](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51651953339)). Locally, with Verilator and `sigrok-cli`:

```bash
pip install -e "sw[dev]"
bash scripts/challenge/blind/build_replay.sh /tmp/blind
bash scripts/challenge/blind/rerun.sh /tmp/blind/rtlsim /tmp/blind/out
```
