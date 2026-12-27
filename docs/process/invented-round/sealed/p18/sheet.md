# HOPLINE: one-way telemetry over two hopping lines

## 1. Purpose

A sensor station on a turning shaft reports to a fixed recorder through two one-way couplers. Nothing can be sent back, so there is no clock wire, no acknowledgement and no request. The **device** is the station (it sends); the **peer** is the recorder (it only listens). The two lines carry a series of single edges. *Which* line has the edge gives one bit, and *how long* it came after the edge before gives another.

One tick is 1/60 microsecond. All times are in ticks. `0x` marks hexadecimal numbers.

## 2. Wires

| Name | Kind | Driven by | Idle level |
|---|---|---|---|
| `P` | out | device, always | 0 |
| `Q` | out | device, always | 0 |

From the end of the device's setup, both lines are at 0 whenever no frame is being sent. There is no ready wire. The peer drives nothing.

## 3. Frame on the lines

A frame is a series of edges. Never do both lines change at the same time. Each edge is one change of level (rising or falling) of one line.

1. **Opener.** `P` rises, and one *opening gap* later `Q` rises. The rise of `P` is the first edge of the frame.
2. **Steps.** Each step carries two bits, a *hop bit* and a *gap bit*, and is one edge:
   - hop bit 0: the edge is on the **same** line as the edge before it; hop bit 1: it is on the **other** line. For the first step, the edge before it is the rise of `Q`.
   - gap bit 0: the edge comes one *short gap* after the edge before it; gap bit 1: one *long gap* after it.
   - The edge inverts the level of its line, whatever that level was.
3. **Closing edge.** After the last step exactly one of the two lines is high (this follows from the frame lengths in section 5). One *closing gap* after the edge of the last step, that line falls. Both lines are now 0 and the frame is over.

### Times

Every gap is measured from one edge to the next edge of the frame, on whichever lines they are. There are two paces, chosen for each exchange.

| Time | From, to | Fast: min / nom / max | Slow: min / nom / max |
|---|---|---|---|
| Opening gap | rise of `P` to rise of `Q` | 152 / 160 / 168 | 312 / 320 / 328 |
| Short gap | edge before to edge of the step | 52 / 60 / 68 | 112 / 120 / 128 |
| Long gap | edge before to edge of the step | 92 / 100 / 108 | 192 / 200 / 208 |
| Closing gap | edge of last step to closing edge | 152 / 160 / 168 | 312 / 320 / 328 |

These times do not depend on the pace:

| Time | From, to | min / nom / max |
|---|---|---|
| Copy pause (ALARM only, section 6) | closing edge of the first frame to first edge of the copy | 600 / 800 / 1000 |
| Quiet time between exchanges | closing edge of the last frame of an exchange to first edge of the next exchange | 600 / any / no maximum |
| Start | call of `transact` to first edge of the frame | 0 / any / 100,000 |

The start limit holds for each exchange, and any wait for the quiet time counts towards it. The peer gives up if the first edge has not come 100,000 ticks after `transact` was called. The peer listens for at most 1,200,000 ticks in all, for a series of ten exchanges; this leaves room for every start to take its maximum.

## 4. Bit and byte order

Everything is sent least significant bit first. Bytes are sent in the order of section 5. Bits 0 and 1 of a byte make its first step, bits 2 and 3 the second, bits 4 and 5 the third, bits 6 and 7 the fourth. In each step the **lower** bit is the hop bit and the **higher** bit is the gap bit. Fields of two bytes are sent low byte first. Negative numbers are in two's complement.

## 5. Frame layout

| Part | Size | Content |
|---|---|---|
| Header byte | 1 byte | bits 0-1: type; bit 2: copy (1 only in the second frame of an ALARM); bit 3: pace (0 fast, 1 slow); bit 4: always 0; bits 5-7: sequence number |
| Length byte | 1 byte | bits 0-4: number n of body bytes; bits 5-7: station number |
| Body | n bytes | depends on the type, see below |
| Check | 14 bits | 7 steps, bit 0 first, section 7 |

A frame therefore has 4 x (2 + n) + 7 steps.

| Type | Name | Body bytes, in order | n |
|---|---|---|---|
| 0 | ALIVE | supply (2 bytes, unsigned), temperature (1 byte, signed) | 3 |
| 1 | READING | channel byte (bits 0-3: channel; bits 4-7: number of samples minus 1), then the packed samples | 1 + sample bytes |
| 2 | ALARM | code (1 byte, unsigned), value (2 bytes, signed), age (2 bytes, unsigned) | 5 |
| 3 | LABEL | the characters of the text in order, one ASCII code per byte | number of characters |

**Packed samples.** Each sample is a signed number of 12 bits. The samples are laid end to end without gaps, first sample first, each with its least significant bit first, and fill the bytes from bit 0 up. If the number of samples is odd, bits 4-7 of the last byte are 0. So m samples take 3m/2 bytes, rounded up. Example: channel 9 with samples -3, 100, 2047 (0xFFD, 0x064, 0x7FF) gives the body `29 FD 4F 06 FF 07`.

## 6. Exchanges

One call of `transact` is one exchange.

- **Sequence number:** 0 in the first exchange after setup, and one more in each following exchange; after 7 comes 0. Exchanges of all types count.
- **ALIVE, READING, LABEL:** exactly one frame, with copy bit 0.
- **ALARM:** exactly two frames. The first has copy bit 0. After the copy pause comes the second, the *copy*: same sequence number, pace, station and body, but copy bit 1, and so its own check value.
- The first edge of an exchange comes only after `transact` was called for it. `transact` must not return before the closing edge of the last frame of the exchange (for ALARM, of the copy) is on the wire.
- Outside these frames there are no edges on either line.

The device receives nothing, so there are no errors, refusals or replies on the wires. The values handed to `transact` are always within the ranges of section 8.

## 7. Check

The check is a cyclic code of 14 bits with the polynomial x^14 + x^13 + x^10 + x^7 + x^5 + x^3 + x^2 + 1. It covers the header byte, the length byte and all body bytes, in the order sent, each byte from bit 0 to bit 7. The register `r` has 14 bits and moves right:

- Start of every frame: r = 0x1A5C.
- For each bit b: let f = (bit 0 of r) XOR b. Shift r right by one place, with 0 coming in at bit 13. If f is 1, then r = r XOR 0x2D49.
- After the last body bit, r is the check value. It is not inverted or changed. It is sent bit 0 first.

**Example.** Bytes `03 A1 4B`:

| After | r |
|---|---|
| start | 0x1A5C |
| byte 0x03 | 0x2C63 |
| byte 0xA1 | 0x068E |
| byte 0x4B | 0x3EAD |

For the first byte, r after each of its eight bits is 0x2067, 0x1033, 0x2550, 0x12A8, 0x0954, 0x04AA, 0x0255, 0x2C63. The check value is 0x3EAD = 16045.

## 8. Values given to `transact`

The exchange is a dict. These keys are always there:

| Key | Value |
|---|---|
| `"type"` | str: `"ALIVE"`, `"READING"`, `"ALARM"` or `"LABEL"` |
| `"station"` | int, 0 to 7 |
| `"slow"` | int, 0 (fast) or 1 (slow) |

These are there only for the type named:

| Type | Key | Value |
|---|---|---|
| ALIVE | `"supply"` | int, 0 to 65535 (millivolts) |
| ALIVE | `"temp"` | int, -128 to 127 (degrees Celsius) |
| READING | `"channel"` | int, 0 to 15 |
| READING | `"samples"` | list of 1 to 8 ints, each -2048 to 2047 |
| ALARM | `"code"` | int, 0 to 255 |
| ALARM | `"value"` | int, -32768 to 32767 |
| ALARM | `"age"` | int, 0 to 65535 (milliseconds since the alarm arose) |
| LABEL | `"text"` | str of 1 to 12 characters, codes 0x20 to 0x7E |

## 9. Return value of `transact`

In every case a dict with exactly two keys, both plain ints:

- `"seq"`: the sequence number of this exchange, 0 to 7.
- `"check"`: the 14-bit check value of the last frame sent in this exchange. For ALARM this is the check value of the copy.

## 10. One complete exchange

First exchange after setup: `{"type": "LABEL", "station": 5, "slow": 0, "text": "K"}`.

Header byte: type 3, copy 0, pace 0, sequence 0: 0x03. Length byte: n = 1, station 5: 0xA1. Body: 0x4B. Check: 0x3EAD. There are 4 x 3 + 7 = 19 steps. With nominal times, counted from the first edge:

| Edge | Hop, gap bit | Time | Line | `P` `Q` after it |
|---|---|---|---|---|
| opener | | 0 | P rises | 1 0 |
| opener | | 160 | Q rises | 1 1 |
| 1 (0x03) | 1, 1 | 260 | P falls | 0 1 |
| 2 | 0, 0 | 320 | P rises | 1 1 |
| 3 | 0, 0 | 380 | P falls | 0 1 |
| 4 | 0, 0 | 440 | P rises | 1 1 |
| 5 (0xA1) | 1, 0 | 500 | Q falls | 1 0 |
| 6 | 0, 0 | 560 | Q rises | 1 1 |
| 7 | 0, 1 | 660 | Q falls | 1 0 |
| 8 | 0, 1 | 760 | Q rises | 1 1 |
| 9 (0x4B) | 1, 1 | 860 | P falls | 0 1 |
| 10 | 0, 1 | 960 | P rises | 1 1 |
| 11 | 0, 0 | 1020 | P falls | 0 1 |
| 12 | 1, 0 | 1080 | Q falls | 0 0 |
| 13 (check) | 1, 0 | 1140 | P rises | 1 0 |
| 14 | 1, 1 | 1240 | Q rises | 1 1 |
| 15 | 0, 1 | 1340 | Q falls | 1 0 |
| 16 | 0, 1 | 1440 | Q rises | 1 1 |
| 17 | 0, 1 | 1540 | Q falls | 1 0 |
| 18 | 1, 1 | 1640 | P falls | 0 0 |
| 19 | 1, 1 | 1740 | Q rises | 0 1 |
| closing | | 1900 | Q falls | 0 0 |

`transact` returns `{"seq": 0, "check": 16045}`.
