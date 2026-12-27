# PLAIT: one-way telemetry over two plaited wires

## 1. Purpose
A sensor head on a rotating shaft reports to a fixed receiver through two isolated couplers. Nothing can be sent back and there is no clock. Every symbol is **one edge on one of the two wires** and carries two bits: *which wire* moves, relative to the previous edge, and *how long* it was since that edge. Because only "same wire" or "other wire" counts, a frame still reads correctly if the two wires are exchanged. Serious alarms use this: they are sent a second time with the wires exchanged.

The device is the sensor head. It only sends; the peer only listens.

## 2. Wires
| name | kind | driven by | idle level |
|---|---|---|---|
| `PLA` | out | device, always | 0 |
| `PLB` | out | device, always | 0 |

There is no ready wire. From the end of its setup on, the device holds both wires at 0 whenever it is not sending a frame.

## 3. Times
One tick is 1/60 microsecond. "Edge" means a rise or a fall. Times between edges hold across both wires.

| name | measured from → to | min | nominal | max |
|---|---|---|---|---|
| MARK | first opening edge → second opening edge | 150 | 160 | 170 |
| SHORT | previous edge → symbol edge, second bit 0 | 52 | 60 | 68 |
| LONG | previous edge → symbol edge, second bit 1 | 90 | 100 | 110 |
| CLOSE | last symbol edge → each closing edge | 150 | 160 | 170 |
| SKEW | between the two closing edges, if there are two | 0 | 0 | 10 |
| COPY | last symbol edge of copy 1 → first opening edge of copy 2 | 560 | 600 | 640 |
| REST | last symbol edge of an exchange → first opening edge of the next exchange | 560 | – | no limit |
| START | call of `transact` → first opening edge | 0 | – | 100,000 |

The peer gives up if START is exceeded. The whole run of 10 exchanges must finish within 1,200,000 ticks.

## 4. Frame
A frame has a **lead wire** and an **other wire**. The lead wire is `PLA`, except in copy 2 of an alarm (section 7), where it is `PLB`. Both wires are 0 before a frame.

1. **Opening.** The lead wire rises. After MARK the other wire rises.
2. **Symbols.** The body bits followed by the 12 check bits are taken in pairs (x, y), in sending order, x first. Each pair is one symbol, which is exactly one edge (the wire concerned changes its level):
   - x = 0: the edge is on the **same** wire as the previous edge. x = 1: it is on the **other** one of the two wires.
   - y = 0: the edge comes SHORT after the previous edge. y = 1: it comes LONG after it.

   For the first symbol, the previous edge is the second opening edge. There is no gap or extra edge between body and check.
3. **Closing.** CLOSE after the last symbol edge, every wire that is 1 falls to 0. That can be two wires, one or none. A wire that is already 0 does not move. If neither is 1, there is no closing edge.

No other edges are allowed.

## 5. Body
Every field is sent **most significant bit first**, in the order given. All frames begin with a header of 10 bits:

| field | bits | meaning |
|---|---|---|
| type | 2 | 0 reading, 1 burst, 2 alarm, 3 beat |
| seq | 3 | sequence number, section 6 |
| station | 5 | 0..31 |

Then, by type:

| type | fields after the header | body bits | symbols with check |
|---|---|---|---|
| reading | channel (4), value (12, two's complement) | 26 | 19 |
| burst | channel (3), count − 1 (3), then `count` bytes of 8 bits | 16 + 8·count | 14 + 4·count |
| alarm | code (6), severity (2) | 18 | 15 |
| beat | uptime (16), supply (8) | 34 | 23 |

**Burst bytes.** The first byte is the first sample. Each further byte is the difference (this sample − the sample before it) modulo 256. Example: samples 200, 190, 195 are sent as 200, 246, 5.

## 6. Sequence number
The first exchange after setup has seq 0. Each further exchange has the seq of the one before plus 1; 7 is followed by 0. All types share this one count. The two copies of an alarm have the same seq and count as one exchange.

## 7. Copies
An alarm with severity 2 or 3 is sent as two frames. Copy 1 has lead wire `PLA`, copy 2 has lead wire `PLB`, and COPY lies between them. The body and check bits of both copies are identical. Alarms with severity 0 or 1, and all other types, are sent as exactly one frame.

## 8. Check bits
Number the body bits 0, 1, 2, … in sending order, starting with the first bit of type.

- **p0..p6**: pj is the XOR of all body bits whose number modulo 7 is j.
- **q0..q4**: qj is the **inverted** XOR of all body bits whose number modulo 5 is j.

They are sent after the body in this order: p0 q0 p1 q1 p2 q2 p3 q3 p4 q4 p5 p6.
**check** is these 12 bits read as one number, with p0 as the most significant bit.

**Example.** Reading, seq 5, station 19, channel 6, value −300 (−300 + 4096 = 3796 = 0xED4):

    type seq station channel value
    00   101 10011   0110    111011010100

The bits that are 1 have the numbers 2 4 5 8 9 11 12 14 15 16 18 19 21 23.

| | j=0 | 1 | 2 | 3 | 4 | 5 | 6 |
|---|---|---|---|---|---|---|---|
| ones with number mod 7 = j | 2 | 2 | 4 | 0 | 3 | 3 | 0 |
| pj | 0 | 0 | 0 | 0 | 1 | 1 | 0 |
| ones with number mod 5 = j | 2 | 3 | 2 | 3 | 4 | | |
| qj | 1 | 0 | 1 | 0 | 1 | | |

Sent: 0 1 0 0 0 1 0 0 1 1 1 0, so check = 0x44E = 1102.

## 9. Exchange dict and return value
`transact` is called once per exchange, with exactly these keys:

| `"type"` (str) | other keys (int, except `samples`) |
|---|---|
| `"reading"` | `station` 0..31, `channel` 0..15, `value` −2048..2047 |
| `"burst"` | `station` 0..31, `channel` 0..7, `samples`: list of 2 to 8 ints, each 0..255 |
| `"alarm"` | `station` 0..31, `code` 0..63, `severity` 0..3 |
| `"beat"` | `station` 0..31, `uptime` 0..65535, `supply` 0..255 |

seq is not in the dict; the device keeps it.

In every case `transact` returns the dict `{"seq": s, "check": c}`: s is the seq that was sent (int 0..7) and c is the check that was sent (int 0..4095, section 8). For an alarm sent twice this is still one dict.

`transact` returns only after the last edge of its exchange. It sends nothing before it is called.

## 10. Errors
The device receives nothing, so there are no errors on the wires, no answers and no repeats except copy 2 of section 7. Values outside the ranges of section 9 never occur.

## 11. A complete exchange
Sixth exchange of a run (so seq is 5):
`{"type": "reading", "station": 19, "channel": 6, "value": -300}`

All times are nominal, in ticks after the first opening edge.

| symbol | bits x y | time | edge |
|---|---|---|---|
| opening | | 0 | PLA rises |
| opening | | 160 | PLB rises |
| 1 | 0 0 | 220 | PLB falls |
| 2 | 1 0 | 280 | PLA falls |
| 3 | 1 1 | 380 | PLB rises |
| 4 | 0 0 | 440 | PLB falls |
| 5 | 1 1 | 540 | PLA rises |
| 6 | 0 1 | 640 | PLA falls |
| 7 | 1 0 | 700 | PLB rises |
| 8 | 1 1 | 800 | PLA rises |
| 9 | 1 0 | 860 | PLB falls |
| 10 | 1 1 | 960 | PLA falls |
| 11 | 0 1 | 1060 | PLA rises |
| 12 | 0 1 | 1160 | PLA falls |
| 13 | 0 0 | 1220 | PLA rises |
| 14 (check) | 0 1 | 1320 | PLA falls |
| 15 (check) | 0 0 | 1380 | PLA rises |
| 16 (check) | 0 1 | 1480 | PLA falls |
| 17 (check) | 0 0 | 1540 | PLA rises |
| 18 (check) | 1 1 | 1640 | PLB rises |
| 19 (check) | 1 0 | 1700 | PLA falls |
| closing | | 1860 | PLB falls (PLA is already 0) |

`transact` returns `{"seq": 5, "check": 1102}`. The next exchange may open at 2260 or later.
