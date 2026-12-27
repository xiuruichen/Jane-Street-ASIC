# SKIVE: one-way telemetry from a rotating shaft

## Purpose
A battery-powered transmitter rides on a rotating shaft and sends readings over an optical gap to a fixed receiver. There is no way back to the shaft, so nothing is ever acknowledged or repeated. **The device on this sheet is the receiver.** It takes one message per exchange, decides whether it is intact and meant for it, and hands over the contents or the reason for refusing them.

All times are in ticks (60 ticks = 1 µs). `0x` marks hexadecimal numbers. Exchanges are counted from 0.

## Wires
| Name | Kind | Driven by | Idle level | Use |
|---|---|---|---|---|
| `LINE` | in | transmitter | 0 | the message |
| `READY` | out | device | 0 | 1 = the device is ready for the next message |

## Times
| Time | Min | Nominal | Max | Measured |
|---|---|---|---|---|
| S, one slot | 57 | 60 | 63 | constant within a message, may differ between messages |
| Edge error | -4 | 0 | +4 | each edge of a message, against its ideal place *i*·S after the rising edge of the start mark (*i* = number of slots since then) |
| Lead | 200 | 1000 | 4000 | `READY` rising to the first rising edge of `LINE` (start mark or stray pulse) |
| Stray pulse | 40 | 100 | 180 | `LINE` rising to `LINE` falling |
| Low after a stray pulse | 600 | 900 | 2000 | its falling edge to the next rising edge |
| `READY` falls, earliest | 200 | - | - | after the rising edge of the start mark |
| `READY` falls, latest | - | - | 300 | after the falling edge that ends the high part of the start mark |
| `transact` returns | 560 | 600 | no limit | after the last falling edge of the message |
| `READY` rises again | 560 | 600 | no limit | after the last falling edge of the message |

The transmitter waits for `READY` as long as necessary, but a run of 12 exchanges, with all pauses and preparation, must be finished within 900,000 ticks.

## READY
- `READY` is 0 from the end of the device's setup until the first exchange is prepared.
- It goes to 1 only after `transact` was called for the exchange and the device has loaded all values of that exchange.
- It stays 1, without interruption, until the start mark arrives. Stray pulses do not change it. It then goes to 0 once, inside the limits of the table.
- It stays 0 until `transact` was called for the next exchange **and** the message is over (see "End of a message"). After the last exchange it stays 0.

## Start mark and stray pulses
A message begins with the start mark: `LINE` high for 5 slots, then low for 2 slots. The first slot of the message proper follows directly.

Light reflections can cause stray pulses while the device waits: high pulses of 40 to 180 ticks. There can be 0 to 3 of them before the start mark of an exchange, each followed by its low time from the table. A stray pulse is not a start mark. The device ignores every one of them and keeps waiting in the same exchange. While the device waits, a high pulse is always either a stray pulse or the high part of a proper start mark.

## Coding
Each byte is sent as two half-bytes, the **high half first**. Each half-byte, with bits d3 (value 8), d2, d1, d0 (value 1), takes 6 slots, in this order:

| Slot | 1 | 2 | 3 | 4 | 5 | 6 |
|---|---|---|---|---|---|---|
| Level | **E** | d3 | d2 | **M** | d1 | d0 |

- Data slots: bit 1 = high, bit 0 = low.
- **E** is the opposite of the level of the slot just before it. Before the first half-byte that is the low end of the start mark, so the first E is high.
- **M** is the opposite of d2 of the same half-byte.

After the last half-byte comes one **closing slot**, which follows the rule for E: it is the opposite of the last d0. Then `LINE` is low.

In an intact message `LINE` therefore never keeps one level for more than 3 slots between the start mark and the closing slot.

## Message
| Byte | Content |
|---|---|
| 0 | high half: `unit` (0-15), low half: `kind` (0-15) |
| 1 | `serial`, 0-255 |
| 2 | `n`, number of payload bytes, 0-16 |
| 3 ... 2+n | payload |
| 3+n, 4+n | check bytes P, then Q |

Unit 15 means "all receivers". 16-bit payload values are sent with the **low byte first**.

| kind | Name | n | Payload, and `values` as returned |
|---|---|---|---|
| 1 | STATE | 4 | speed (unsigned 16 bit), temperature (signed 16 bit): `[speed, temperature]` |
| 2 | WAVE | 2, 4, ... 16 | n/2 strain samples (each signed 16 bit), in the order sent: `[s0, s1, ...]` |
| 3 | ALERT | 3 | code (unsigned 8 bit), measured value (unsigned 16 bit): `[code, value]` |
| 4 | REST | 0 | the transmitter goes to sleep: `[]` |

Signed values are in two's complement and are returned as numbers from -32768 to 32767. Any other kind, and any kind above with an `n` that is not in its row, is **unknown**.

## Check rule
P and Q are 8-bit numbers. They start from the 16-bit site number, which is the same for all units on one machine: P = high byte of `site`, Q = low byte. For each byte *b* from byte 0 to the last payload byte, in the order sent:

1. P = (rotl(P xor *b*, 3) + Q) mod 256
2. Q = rotl(Q xor P, 1), with the new P

rotl(x, r) rotates an 8-bit number left by r places. The final P and Q are the check bytes.

Example: `site` = 0x3A5C, bytes `63 29 03 12 45 01`:

| b | P xor b | rotl 3 | new P | Q xor P | new Q |
|---|---|---|---|---|---|
| start | | | 3A | | 5C |
| 63 | 59 | CA | 26 | 7A | F4 |
| 29 | 0F | 78 | 6C | 98 | 31 |
| 03 | 6F | 7B | AC | 9D | 3B |
| 12 | BE | F5 | 30 | 0B | 16 |
| 45 | 75 | AB | C1 | D7 | AF |
| 01 | C0 | 06 | B5 | 1A | 34 |

Check bytes: `B5 34`.

## Damage
Damage changes the level of whole slots after the start mark, or cuts the message off, after which `LINE` stays low, or both. The start mark is never damaged. Edges stay within the timing table. Until a damaged message is over, `LINE` never keeps one level for more than 460 ticks.

## What the device decides
It reads the slots in order. The first line that applies gives the status:

1. An E or M slot has the wrong level: **`"broken"`**. The rest of the message is not interpreted. A message that was cut off ends here too.
2. Byte 2 has been read completely and n is above 16 (17 to 255): **`"length"`**. The rest is not interpreted.
3. All 5+n bytes have been read and the closing slot has the wrong level: **`"broken"`**.
4. The received check bytes differ from the computed P and Q: **`"check"`**.
5. The message's unit is neither the `unit` of the exchange nor 15: **`"other"`**, also when the message is unknown.
6. The message is unknown as defined above: **`"unknown"`**.
7. Otherwise: **`"good"`**.

The order is binding when several lines apply. In particular, unit and kind count only in an undamaged message: a message that is damaged by lines 1 to 4 gets the status of that line, whatever its unit, kind and n appear to be. If both the closing slot and the check bytes are wrong, the status is `"broken"`.

## End of a message
Whatever the status, the message is over when `LINE` has been low for 600 ticks without interruption (at least 560). Until then the device treats nothing on `LINE` as a new message, even if it decided on the status long before. `transact` itself returns only after the message is over, at least 560 ticks after its last falling edge, also after the last exchange. It is not enough to return earlier and hold back `READY`. Every exchange contains exactly one message, whatever its status.

## Exchange dict
| Key | Range | Meaning |
|---|---|---|
| `unit` | int, 0-14 | the unit that this receiver listens to |
| `site` | int, 0-65535 | start value of the check rule |

Both can change with every exchange.

## Return value of `transact`
Always a dict with exactly these five keys:

| `status` (str) | `unit` | `kind` | `serial` | `values` |
|---|---|---|---|---|
| `"good"` | as received (int) | int | int | list of int, as in the table of kinds |
| `"unknown"` | as received (int) | int | int | list of the n payload bytes, each 0-255, in the order sent |
| `"other"` | as received (int) | None | None | None |
| `"check"`, `"length"`, `"broken"` | None | None | None | None |

For a message to all receivers, `unit` is returned as 15.

## A complete exchange
The user calls `transact` with `{"unit": 6, "site": 14940}` (14940 = 0x3A5C). The device loads the values and raises `READY`. After 1000 ticks the transmitter sends an ALERT with serial 41, code 18 and value 325: bytes `63 29 03 12 45 01 B5 34`. The slots (1 = high) are:

```
start mark  1111100
63          101010 100111
29          000110 110101
03          000100 100111
12          000101 000110
45          101000 101001
01          000100 100101
B5          010111 001001
34          000111 001000
closing     1          then low
```

These are 7 + 96 + 1 = 104 slots. With S = 60 and exact edges, counted from the rising edge of the start mark: the mark falls at 300, `READY` falls between 200 and 600, the first E rises at 420, and the last falling edge is at 6240. The message is over at 6840, and `transact` returns

```
{"status": "good", "unit": 6, "kind": 3, "serial": 41, "values": [18, 325]}
```

`READY` stays 0 until the next exchange has been requested and prepared.
