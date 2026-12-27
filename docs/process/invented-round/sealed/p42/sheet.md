# CAIRN: one-way link from a borehole probe to a recorder

## 1. Purpose
A probe (the **device**) reports to a recorder that sleeps most of the time (the **peer**). The recorder only listens. The probe wakes it, announces a frame, and sends one message: a sign of life, a reading, an alarm or a short note. Nothing ever comes back.

One tick is 1/60 microsecond. All times are in ticks. `0x` marks hexadecimal numbers.

## 2. Wires

| Name | Kind | Driven by | Idle level | Use |
|---|---|---|---|---|
| WAKE | out | device | 0 | high around each frame |
| STEP | out | device | 0 | clock |
| LA | out | device | 0 | lane A |
| LB | out | device | 0 | lane B |

There is no ready wire. After its setup the device keeps all four wires at 0 whenever it is not sending a frame.

## 3. Frame on the wires
A frame is made of these parts, in this order:

1. WAKE rises.
2. **Herald:** one long STEP pulse. An **alarm** frame has **two** heralds; every other frame has exactly one. LA and LB stay 0 from before WAKE rises until the last herald has fallen.
3. **Cells:** each cell is 8 bits, sent as 4 short STEP pulses (section 4). There are no other pulses between cells, only a longer low time.
4. **Closing step:** one long STEP pulse during which LA = LB = 0.
5. WAKE falls. LA and LB stay 0 from the closing step on.

STEP moves only while WAKE is high. WAKE rises once and falls once per frame.

### Times

| Name | Measured from ... to ... | min | nominal | max |
|---|---|---|---|---|
| lead | WAKE rise to first herald's STEP rise | 600 | 900 | 1500 |
| long high | STEP rise to STEP fall, each herald and the closing step | 200 | 240 | 300 |
| short high | STEP rise to STEP fall, every pulse of a cell | 40 | 50 | 70 |
| short low | STEP fall to next STEP rise, between two pulses of the same cell | 40 | 50 | 70 |
| pause | STEP fall to next STEP rise: between two heralds, from the last herald to the first cell, between two cells, and from the last cell to the closing step | 100 | 120 | 160 |
| tail | closing step's STEP fall to WAKE fall | 100 | 150 | 300 |
| rest | WAKE fall to the next frame's WAKE rise | 400 | - | - |
| lane setup | last change of LA or LB to the next STEP rise | 20 | - | - |

From the last herald's fall to the closing step's rise, LA and LB may change only while STEP is low: not before the STEP fall, and no later than the lane setup time before the next STEP rise. In one low time, each lane changes at most once. LA and LB need not change at the same moment.

## 4. Coding: the ring
The two lanes together show a **position** from 0 to 3:

| Position | LA | LB |
|---|---|---|
| 0 | 0 | 0 |
| 1 | 1 | 0 |
| 2 | 1 | 1 |
| 3 | 0 | 1 |

A cell is split into four 2-bit numbers, **most significant pair first**: bits 7-6, 5-4, 3-2, 1-0. Each number v (0 to 3) is sent by one short pulse. In the low time before that pulse the position moves by v:

- in cells with an even index (0, 2, 4, ...): new position = (old position + v) mod 4
- in cells with an odd index (1, 3, 5, ...): new position = (old position - v) mod 4

Cells are numbered from 0 in each frame, counting all cells including the check. The position is 0 at the start of each frame. It carries on from cell to cell and is not reset between them. The new position is on the lanes while STEP is high. If v is 0 the lanes do not move. In the pause before the closing step the position goes to 0, whatever it was; this carries no data.

## 5. Cells of a frame

| Index | Cell | Content |
|---|---|---|
| 0 | HEAD | bits 7-6 kind code, bits 5-3 station, bits 2-0 serial |
| 1 | SIZE | bits 7-4: n - 1; bits 3-0: 15 - (n - 1), where n is the number of body cells (1 to 16) |
| 2 to n+1 | body | see below |
| n+2 | P | check, first cell |
| n+3 | Q | check, second cell |

Numbers of more than one cell are sent **low cell first**.

| Kind | Code | Heralds | n | Body cells in order |
|---|---|---|---|---|
| alive | 0 | 1 | 5 | uptime (3 cells), supply (2 cells) |
| reading | 1 | 1 | 4 | 16 x channel + places (1 cell), value (3 cells, two's complement, 24 bits) |
| alarm | 2 | 2 | 3 | code (1 cell), age (2 cells) |
| note | 3 | 1 | length of text | the ASCII codes of the text, first character first |

**Serial:** the first frame after setup has serial 0. Each frame sent adds 1; 7 is followed by 0. All kinds share one count.

## 6. Check rule
P and Q are 8-bit numbers. At the start of each frame P = 0x5A and Q = 0xC3. For every cell c from HEAD to the last body cell, in the order sent:

1. P = (P xor c), rotated left by 3 bits within 8 bits
2. Q = ((Q + P) mod 256), rotated left by 1 bit within 8 bits, using the new P

The final P and then the final Q are sent.

Example, for the cells 68 3C 21 D4 FE FF (hexadecimal):

| c | P xor c | new P | (Q + P) mod 256 | new Q |
|---|---|---|---|---|
| 68 | 32 | 91 | 54 | A8 |
| 3C | AD | 6D | 15 | 2A |
| 21 | 4C | 62 | 8C | 19 |
| D4 | B6 | B5 | CE | 9D |
| FE | 4B | 5A | F7 | EF |
| FF | A5 | 2D | 1C | 38 |

P = 0x2D and Q = 0x38 are sent.

## 7. Exchange and return value
Exchange k starts when `transact` is called for it. Each exchange sends one frame, except an empty note. The exchange dict always has `kind` and `station`, plus the keys of its kind:

| Key | In | Type and range |
|---|---|---|
| `kind` | all | str: `"alive"`, `"reading"`, `"alarm"` or `"note"` |
| `station` | all | int, 0 to 7 |
| `uptime` | alive | int, 0 to 16777215 (seconds) |
| `supply` | alive | int, 0 to 65535 (millivolts) |
| `channel` | reading | int, 0 to 15 |
| `places` | reading | int, 0 to 9 (decimal places of the value) |
| `value` | reading | int, -8388608 to 8388607 |
| `code` | alarm | int, 0 to 255 |
| `age` | alarm | int, 0 to 65535 (milliseconds since the alarm arose) |
| `text` | note | str, 0 to 16 characters, each with a code from 0x20 to 0x7E |

Values outside these ranges do not occur.

**Frame sent.** `transact` returns, after WAKE has fallen, a dict with exactly these keys, all plain int:

- `"serial"`: the serial sent in this frame, 0 to 7
- `"cells"`: number of all cells in the frame, n + 4
- `"check"`: 256 x P + Q

**Empty note** (`text` is `""`). The device sends nothing: no wire moves. The serial count does not advance. `transact` returns `None`.

**Limits on waiting.** WAKE must rise within 200,000 ticks after `transact` is called; then the peer gives up. The whole run, of 10 exchanges, must end within 1,200,000 ticks. Any pause between exchanges is allowed, as long as the rest time is kept. No wire moves before the first exchange is asked for, or between exchanges.

**Errors.** The peer drives no wire, so the device can detect no error and never repeats a frame. There are no other cases.

## 8. A complete exchange
This is the first exchange after setup, with nominal times:

`{"kind": "reading", "station": 5, "channel": 2, "places": 1, "value": -300}`

- HEAD = 1 x 64 + 5 x 8 + 0 = 0x68. SIZE: n = 4, so 0x3C.
- Body: 2 x 16 + 1 = 0x21. The value -300 is 0xFFFED4, sent as D4 FE FF.
- Check (section 6): 2D 38.

| Index | Cell | Numbers v | Positions during the four pulses | First STEP rise |
|---|---|---|---|---|
| 0 | 68 | 1 2 2 0 | 1 3 1 1 | 1260 |
| 1 | 3C | 0 3 3 0 | 1 2 3 3 | 1730 |
| 2 | 21 | 0 2 0 1 | 3 1 1 2 | 2200 |
| 3 | D4 | 3 1 1 0 | 3 2 1 1 | 2670 |
| 4 | FE | 3 3 3 2 | 0 3 2 0 | 3140 |
| 5 | FF | 3 3 3 3 | 1 2 3 0 | 3610 |
| 6 | 2D | 0 2 3 1 | 0 2 1 2 | 4080 |
| 7 | 38 | 0 3 2 0 | 2 3 1 1 | 4550 |

Times count from the WAKE rise at 0. The herald is high from 900 to 1140. Within a cell the pulses rise every 100 ticks. The last cell's last pulse falls at 4900. The position then goes to 0, and the closing step is high from 5020 to 5260. WAKE falls at 5410.

`transact` returns `{"serial": 0, "cells": 8, "check": 11576}` (11576 = 0x2D38).
