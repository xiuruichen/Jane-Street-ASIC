# STILE: stepwise transfer from a meter that may stall

## 1. Purpose

A self-powered meter (the **peer**) lives on harvested energy. It hands its records to a mains-powered collector (the **device**) one small step at a time, as fast or as slowly as its energy allows. It may run dry in the middle of a message. The device takes every step at its own pace, notices when a message has been broken off, says so on a wire, and is then ready for the next message. Data flows only from the peer to the device.

One tick is 1/60 of a microsecond. All times are in ticks. All numbers are decimal unless they start with 0x.

## 2. Wires

| Name | Kind | Driven by | Idle | Meaning |
|---|---|---|---|---|
| ASK | in | peer | 0 | every edge, rising or falling, asks for one step |
| L0, L1, L2 | in | peer | 0 | three lanes that carry one number 0..7; L0 is worth 1, L1 is worth 2, L2 is worth 4 |
| GOT | out | device | 0 | every edge acknowledges one step |
| SLIP | out | device | 0 | one high pulse tells that a message was broken off |
| RDY | out | device | 0 | high while the device is ready for the next message |

From the end of its setup on, the device holds GOT, SLIP and RDY at 0 except where this sheet says otherwise.

## 3. Steps

A step goes like this:

1. The peer puts a number on the lanes.
2. The peer changes ASK. The lanes were stable before this edge and stay stable until the GOT edge of this step.
3. When the device has taken the number, it changes GOT to the level that ASK now has. This happens once per step and only after the ASK edge.

ASK and GOT are both 0 before a message. So the 1st, 3rd, 5th... step is a rising edge of ASK, and the 2nd, 4th, 6th... step a falling edge.

**Lane coding.** Each step carries a value v, 0..7. On a rising edge of ASK the lanes show v. On a falling edge of ASK they show 7 - v (all three lanes inverted).

**No fixed rate.** GOT has no deadline as part of the protocol: the peer waits. Only two outer limits exist. A peer that sees no GOT edge for 20,000 ticks after its ASK edge treats the device as dead, which is a failure. And a whole run has a limited length, see the end of section 8.

## 4. Bytes

Each byte b travels in three steps, low bits first, together with an end mark E:

| Step of the byte | Value v |
|---|---|
| first | bits 2..0 of b |
| second | bits 5..3 of b |
| third | 4 x E + bits 7..6 of b |

E is 1 in the last byte of the message and 0 in every other byte. It is the only sign of the length of a message.

**Landing step.** If a message has an odd number of bytes, its number of steps is odd, and ASK would be left at 1. Then the peer adds one more step, with v = 0. It belongs to no byte. It is acknowledged like any other step, and its value need not be looked at. After an even number of bytes there is no landing step.

A message is **complete** when the byte with E = 1 has arrived, the landing step (if there is one) has been made, and GOT is back at 0.

## 5. Message

| Byte | Name | Contents |
|---|---|---|
| 1 | HEAD | bits 7..5: kind, 0..7; bits 4..0: serial, 0..31 |
| 2 | SOURCE | number of the meter, 0..255 |
| 3 ... | LOAD | 0 to 20 bytes, depending on the kind |
| last but one | CHECK, low byte | see section 6 |
| last | CHECK, high byte | has E = 1 |

A message has 4 to 24 bytes. Every number of two bytes is sent low byte first.

| Kind | Name | LOAD | `value` in the result |
|---|---|---|---|
| 0 | alive | none | None |
| 1 | reading | 1 to 10 readings, each a signed 16-bit number (two's complement) | list of int, -32768..32767, in the order received; a single reading gives a list of one |
| 2 | note | 1 to 20 characters, codes 32..126 (ASCII) | str |
| 3 | supply | 3 bytes: stored voltage in millivolts (unsigned, 16 bits), then number of restarts (1 byte) | list of two int: [millivolts, restarts] |
| 4..7 | reserved | 0 to 20 bytes of any value | list of int: the LOAD bytes in the order received, [] if there are none |

A message with a correct CHECK always has a LOAD that fits its kind. The peer never sends fewer than 4 or more than 24 bytes in a complete message, and E is always correct, even in a damaged message.

## 6. Check rule

Number the bytes HEAD, SOURCE and LOAD from 1 to m (CHECK is not counted) and call them b1 ... bm. Then

    S     = b1 x 11 + b2 x 18 + b3 x 25 + ... + bi x (7 x i + 4) + ... + bm x (7 x m + 4) + 211 x m
    CHECK = 64006 - (S mod 64007)

The message is **damaged** if the received 16-bit CHECK differs from this in any bit of either byte.

**Example 1.** Bytes 0x69 0x5A 0x30 0x0C 0x05, m = 5:
S = 105 x 11 + 90 x 18 + 48 x 25 + 12 x 32 + 5 x 39 + 211 x 5 = 1155 + 1620 + 1200 + 384 + 195 + 1055 = 5609.
CHECK = 64006 - 5609 = 58397 = 0xE41D. It is sent as 0x1D, 0xE4.

**Example 2.** 22 bytes, all 0xFF, m = 22:
S = 255 x 1859 + 211 x 22 = 478687. S mod 64007 = 30638. CHECK = 33368 = 0x8258. It is sent as 0x58, 0x82.

## 7. Exchange

One exchange is one message, complete or broken off. The peer starts every exchange.

1. After `transact` has been called, the device raises RDY. It may do so only when the exchange before is over (see below).
2. The peer waits for RDY high and then makes the first step. The device waits for it as long as it takes. RDY stays high until the first ASK edge.
3. RDY goes low after the first ASK edge of the message (time T1). It stays low until the next exchange has been prepared as in point 1.
4. The steps follow until the message is complete or broken off.

A **complete** message is over with its last GOT edge. SLIP stays low during the whole exchange. A damaged message is acknowledged to its end like any other. The device gives no sign of the damage on the wires.

**Broken-off message.** The peer can stop for good after any acknowledged step before the message is complete, even when only the landing step is missing. In that case, too, the message is broken off and not complete, although all its bytes have arrived. ASK and the lanes then stay frozen at whatever levels they have. The device waits for the next ASK edge for the time `patience`, which its user chose for this exchange. If no edge has come by then:

1. The device raises SLIP (T2) and lowers it again (T3).
2. If GOT is 1, the device sets it to 0 while SLIP is high: not before SLIP rises and not after SLIP falls. If GOT is 0, it stays 0.
3. After SLIP has fallen, the peer returns the lanes to 0 and then ASK to 0, if they were 1. This falling edge of ASK is not a step. The device does not acknowledge it: GOT stays 0.
4. The exchange is over when SLIP has fallen and ASK is 0.

The patience applies only between two steps of a message. It does not apply before the first step or after a complete message. The first ASK edge may well come later after the rise of RDY than `patience`; SLIP stays low all the same.

`transact` returns after the exchange is over, never before. After a message broken off with ASK at 1, this means after ASK has gone back to 0. Any pause between exchanges is allowed within the limit at the end of section 8.

## 8. Times

Times that the device keeps:

| Name | From | To | Min | Nominal | Max |
|---|---|---|---|---|---|
| T1 | first ASK edge of the message | RDY falls | 0 | 100 | 400 |
| T2 | last GOT edge | SLIP rises (message broken off) | patience - 100 | patience | patience + 200 |
| T3 | SLIP rises | SLIP falls | 200 | 300 | 400 |
| - | ASK edge | GOT edge | after the ASK edge | - | no deadline |

Times that the peer keeps:

| From | To | Min | Nominal | Max |
|---|---|---|---|---|
| RDY high, and the lanes back at 0 after the exchange before | lanes set for the first step | 100 | 400 | 2000 |
| GOT edge | lanes set for the next step | 10 | 60 | 200 |
| lanes set | ASK edge | 30 | 60 | 100 |
| the same, when the peer hesitates (at most twice in a message) | ASK edge | 300 | 800 | 1300 |
| last GOT edge of a complete message | lanes back to 0 | 10 | 60 | 200 |
| SLIP falls | lanes back to 0 | 200 | 500 | 1000 |
| lanes back to 0 after SLIP | ASK back to 0 (only if it was 1) | 20 | 50 | 100 |

So a peer that is still alive makes its next ASK edge at most 1500 ticks after a GOT edge. All three lanes change at the same moment. When a value repeats, the lanes may show no change at all.

**Length of a run.** A run has 12 exchanges with at most 650 steps in all, and must be finished within 1,200,000 ticks, pauses included. The peer's own times and the patience take at most 290,000 ticks of this. A device therefore always finishes in time if both of these hold:

- it takes at most 1000 ticks from ASK edge to GOT edge, on average over the run;
- at most 20,000 ticks pass from the end of one exchange (or the start of the run) to the next rise of RDY, on average over the run.

These two are not limits for a single step or a single pause. Only the total of 1,200,000 ticks counts.

## 9. What the user hands over

The exchange dict has one key:

| Key | Type | Range | Meaning |
|---|---|---|---|
| `patience` | int | 2500..8000 | ticks of silence after which a message counts as broken off (T2) |

It may differ from exchange to exchange.

## 10. What `transact` returns

It always returns a dict with exactly the keys shown.

| Case | Result |
|---|---|
| complete, CHECK correct, not a repeat | `{"status": "ok", "kind": int, "serial": int, "source": int, "value": see section 5}` |
| complete, CHECK correct, a repeat | the same, with `"status": "repeat"` |
| complete, CHECK wrong | `{"status": "damaged", "bytes": n}`; n counts all bytes received, HEAD to CHECK, 4..24 |
| broken off | `{"status": "broken", "steps": s}`; s is the number of steps acknowledged, at least 1 |

**Repeat.** A meter that has lost its power may send a record again. A message with a correct CHECK is a repeat if both its source and its serial equal those of the latest earlier message with a correct CHECK in this run, whatever the kind and the LOAD of the two. Only that one latest message counts: if a correct message with another source or serial came in between, the message is not a repeat. Damaged and broken-off messages are passed over in this comparison: they neither count as the earlier message nor erase it. The first message with a correct CHECK is never a repeat.

## 11. A complete worked exchange

The user calls `transact` with `{"patience": 4000}`. No message came before. The meter 90 sends kind 3, serial 9: 3120 millivolts, 5 restarts.

HEAD = 3 x 32 + 9 = 0x69, SOURCE = 0x5A, LOAD = 0x30 0x0C 0x05, CHECK as in example 1 = 0x1D 0xE4. That makes 7 bytes, 21 steps and a landing step.

| Steps | Byte | E | Values v | ASK edges | Numbers on the lanes |
|---|---|---|---|---|---|
| 1-3 | 0x69 | 0 | 1 5 1 | rise fall rise | 1 2 1 |
| 4-6 | 0x5A | 0 | 2 3 1 | fall rise fall | 5 3 6 |
| 7-9 | 0x30 | 0 | 0 6 0 | rise fall rise | 0 1 0 |
| 10-12 | 0x0C | 0 | 4 1 0 | fall rise fall | 3 1 7 |
| 13-15 | 0x05 | 0 | 5 0 0 | rise fall rise | 5 7 0 |
| 16-18 | 0x1D | 0 | 5 3 0 | fall rise fall | 2 3 7 |
| 19-21 | 0xE4 | 1 | 4 4 7 | rise fall rise | 4 3 7 |
| 22 | landing | - | 0 | fall | 7 |

On the wires, with nominal times and a device that takes 50 ticks for each step (tick 0 is the rise of RDY):

| Tick | Event |
|---|---|
| 0 | RDY rises |
| 400 | lanes show 1 (L0 = 1, L1 = 0, L2 = 0) |
| 460 | ASK rises: step 1 |
| 510 | GOT rises |
| 560 | RDY falls |
| 570 | lanes show 2 |
| 630 | ASK falls: step 2 |
| 680 | GOT falls |
| ... | one step every 170 ticks |
| 4030 | ASK falls: step 22, the landing step |
| 4080 | GOT falls: the message is complete, the exchange is over |
| 4140 | lanes back to 0 |

`transact` returns `{"status": "ok", "kind": 3, "serial": 9, "source": 90, "value": [3120, 5]}`.

Had the meter stopped after step 9, GOT would have risen for the last time at tick 460 + 8 x 170 + 50 = 1870. SLIP would rise at tick 5870 and fall at 6170, GOT would fall between these two, and the peer would lower ASK at about tick 6720. `transact` would return `{"status": "broken", "steps": 9}`.
