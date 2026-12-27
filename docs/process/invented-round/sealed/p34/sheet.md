# Quintflip: one-way reports over five flipping wires

## 1 Purpose
A sealed probe reports readings, bursts of samples, events and signs of life to a listener through five isolators. There is no clock wire and no way back. A symbol is the *set of wires that change level together*, never the levels themselves, and every symbol changes at least three of the five wires. The listener therefore finds each symbol without a clock, and an isolator that inverts its wire does no harm.

The device is the probe. It only sends. The listener never drives a wire, never answers and never reports an error.

## 2 Wires

| Name | Kind | Driven by | Idle level |
|---|---|---|---|
| L0 | out | device, always | 0 |
| L1 | out | device, always | 0 |
| L2 | out | device, always | 0 |
| L3 | out | device, always | 0 |
| L4 | out | device, always | 0 |

"Rest" means that all five wires are 0. The wires are at rest from the end of the device's setup until the first frame, and between frames.

## 3 Changes and times
A **change** is one or more wires changing level together. Within a change each wire has at most one edge. The time of a change is the time of its **first** edge. One tick is 1/60 microsecond.

| Time | From | To | Min | Nominal | Max |
|---|---|---|---|---|---|
| Skew | first edge of a change | last edge of the same change | 0 | 0 | 8 |
| Opening hold | opening change | change of symbol 1 | 160 | 180 | 200 |
| Symbol time | change of a symbol | change of the next symbol | 50 | 60 | 70 |
| Closing hold | change of the last symbol | return to rest | 150 | 180 | 210 |
| Pause | last edge of a frame | opening change of the next frame | 600 | - | - |
| Start | call of `transact` | opening change of its frame | 0 | - | 100,000 |

The listener gives up when the start takes longer than its maximum. Each symbol time is judged on its own.

## 4 Frame on the wires
1. **Opening change:** from rest, all five wires go to 1. This carries no data.
2. **Symbols:** after the opening hold come the symbols of the frame, one nibble (4 bits) each, one symbol time apart.
3. **Return to rest:** after the closing hold all wires that are 1 go to 0 in one change. If the last symbol has already left all five wires at 0, there is no such change and the wires simply stay at 0.

The wires may also be all 0 for one symbol time in the middle of a frame; that has no special meaning. Nothing else may happen on the wires: one call of `transact` gives exactly one frame.

## 5 Coding of a nibble
Bit b of the nibble (bit 0 is worth 1, bit 3 is worth 8) belongs to wire Lb.

- Nibble with **at most two** 1 bits: L4 flips, and each of L0 to L3 flips if its bit is **0**.
- Nibble with **three or four** 1 bits: L4 stays, and each of L0 to L3 flips if its bit is **1**.

"Flips" means that the wire changes to the opposite of its present level. All other wires keep their level. The full table (1 = flips), in the order L4 L3 L2 L1 L0:

| Nibble | Flips | Nibble | Flips | Nibble | Flips | Nibble | Flips |
|---|---|---|---|---|---|---|---|
| 0 | 11111 | 4 | 11011 | 8 | 10111 | C | 10011 |
| 1 | 11110 | 5 | 11010 | 9 | 10110 | D | 01101 |
| 2 | 11101 | 6 | 11001 | A | 10101 | E | 01110 |
| 3 | 11100 | 7 | 00111 | B | 01011 | F | 01111 |

## 6 Frame layout
The nibbles are sent in this order:

| Symbol | Field | Content |
|---|---|---|
| 1 | type | 0 alive, 1 reading, 2 burst, 3 event |
| 2 | urgent and sequence | bit 3 = `urgent`, bits 2 to 0 = sequence number |
| 3 | probe | `probe` |
| 4 | length | number of body **bytes**, B |
| 5 to 4+2B | body | B bytes, each with its high nibble first |
| 5+2B to 7+2B | check | 12 bits, highest nibble first |

**Sequence number.** The device counts its frames itself. The first frame after setup has 0. The next ones have 1, 2, 3, 4, 5, 6, 7, then 1 again, and so on. The number 0 never comes back, so it tells the listener that the probe has restarted. All types share the one count.

**Body.** Numbers of more than one byte are sent with the most significant byte first. Signed numbers are two's complement.

| Type | B | Body bytes in order |
|---|---|---|
| alive | 2 | `uptime` (2 bytes) |
| reading | 3 | `channel` in the high nibble and `scale` (signed, 4 bits) in the low nibble; `value` (signed, 2 bytes) |
| burst | 2 + 2n | `channel` and `scale` as above; `interval` (1 byte); the n samples in list order (signed, 2 bytes each) |
| event | 4 | `code` (1 byte); `time` (3 bytes) |

The longest frame has 14 body bytes and 35 symbols.

## 7 Check
The check is a 12-bit cyclic code over **all nibbles before it** (type to end of body), in the order sent, each nibble with bit 3 first.

- Polynomial x^12 + x^11 + x^8 + x^7 + x^5 + x^2 + 1, written 0x9A5 without the x^12 term.
- The 12-bit register starts at 0x6C3 for every frame.
- For each data bit: take (bit 11 of the register) XOR (data bit); shift the register left by one, keep 12 bits, with 0 coming in at bit 0; if the result of the XOR was 1, XOR the register with 0x9A5.
- The register after the last data bit is the check. It is not inverted or reversed.

**Example.** Nibbles 1 8 5 3 2 D F E D 4. The four bits 0, 0, 0, 1 of the first nibble take the register from 6C3 to D86, 2A9, 552, 301. After each whole nibble it holds:

| Nibble | 1 | 8 | 5 | 3 | 2 | D | F | E | D | 4 |
|---|---|---|---|---|---|---|---|---|---|---|
| Register (hex) | 301 | 209 | FA1 | 738 | 65E | 7F9 | EC3 | C30 | AA5 | D97 |

The check is 0xD97, sent as the nibbles D, 9, 7.

## 8 The exchange dict
Every dict has these keys:

| Key | Values |
|---|---|
| `type` | the str `"alive"`, `"reading"`, `"burst"` or `"event"` |
| `urgent` | int 0 or 1 |
| `probe` | int 0 to 15 |

It also has the keys of its type, and no others:

| Type | Key | Values |
|---|---|---|
| alive | `uptime` | int 0 to 65535 |
| reading, burst | `channel` | int 0 to 15 |
| reading, burst | `scale` | int -8 to 7 |
| reading | `value` | int -32768 to 32767 |
| burst | `interval` | int 1 to 255 |
| burst | `samples` | list of 2 to 6 int, each -32768 to 32767 |
| event | `code` | int 0 to 255 |
| event | `time` | int 0 to 16777215 |

Values outside these ranges do not occur.

## 9 What `transact` returns
`transact` returns after the closing hold is over and the wires are at rest. For every type it returns a dict with exactly two keys, both plain int:

- `"seq"`: the sequence number that was sent in this frame, 0 to 7 (without the urgent bit)
- `"check"`: the check that was sent in this frame, 0 to 4095

There are no other cases. The device cannot learn whether anybody listens, so it never repeats a frame and never reports an error.

## 10 A complete exchange
First exchange after setup:

`{"type": "reading", "urgent": 1, "probe": 5, "channel": 2, "scale": -3, "value": -300}`

Type 1; urgent 1 with sequence 0 gives 8; probe 5; length 3; body bytes 2D FE D4; check D97. With nominal times, counted from the opening change:

| Tick | What | Flips L4..L0 | Levels afterwards L4..L0 |
|---|---|---|---|
| 0 | opening change | 11111 | 11111 |
| 180 | 1 (type) | 11110 | 00001 |
| 240 | 8 (urgent and sequence) | 10111 | 10110 |
| 300 | 5 (probe) | 11010 | 01100 |
| 360 | 3 (length) | 11100 | 10000 |
| 420 | 2 (body) | 11101 | 01101 |
| 480 | D (body) | 01101 | 00000 |
| 540 | F (body) | 01111 | 01111 |
| 600 | E (body) | 01110 | 00001 |
| 660 | D (body) | 01101 | 01100 |
| 720 | 4 (body) | 11011 | 10111 |
| 780 | D (check) | 01101 | 11010 |
| 840 | 9 (check) | 10110 | 01100 |
| 900 | 7 (check) | 00111 | 01011 |
| 1080 | return to rest | 01011 | 00000 |

`transact` returns `{"seq": 0, "check": 3479}`. The next frame has sequence number 1 and opens at tick 1680 or later.
