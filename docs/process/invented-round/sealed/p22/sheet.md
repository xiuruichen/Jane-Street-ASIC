# Ringstep: records from a field station to a listener of any speed

## 1. Purpose
A field station (the **device**) hands its records to a **listener**: a printer, an archive, a radio. Listeners differ widely in speed and may stall at any moment, for example while paper moves. Ringstep therefore has no clock rate. The station requests every step on one wire, and the listener acknowledges it on another. Three lines show a position on a ring of eight. The information is in how far the position *moves*, never in the position itself. Data flows only from the device to the listener.

## 2. Wires

| Wire | Kind | Driven by | Idle level | Use |
|---|---|---|---|---|
| `D0` | out | device | 0 | position, weight 1 |
| `D1` | out | device | 0 | position, weight 2 |
| `D2` | out | device | 0 | position, weight 4 |
| `REQ` | out | device | 0 | each edge, rising or falling, requests one step |
| `ACK` | in | listener | 0 | each edge acknowledges one step |

The position is `P = D0 + 2*D1 + 4*D2`, from 0 to 7. There is no ready wire: the device starts every exchange. Once its setup is over, the device holds all four of its wires at 0 whenever no frame is being sent.

## 3. Steps
One exchange sends one frame. A frame is a sequence of steps, numbered from 1. For every step:

1. The device puts the position of this step on `D0`..`D2`. Each line changes at most once per step.
2. The device changes `REQ` once: it rises in odd steps and falls in even steps.
3. The listener reads the lines and changes `ACK` to the same level as `REQ`.
4. Only after this `ACK` edge may the device go on to the next step.

From the `REQ` edge until the hold time after the `ACK` edge is over, the three lines keep their levels. `REQ` keeps its level until the recovery time is over.

Times in ticks (1 tick = 1/60 microsecond), measured on the wires:

| Time | From | To | Min | Nominal | Max |
|---|---|---|---|---|---|
| Setup | last change of any of `D0`..`D2` for this step | `REQ` edge of this step | 20 | 40 | no limit of its own |
| Acknowledge (listener) | `REQ` edge | `ACK` edge of the same step | 20 | 100 | 8000 |
| Hold | `ACK` edge | first change of any of `D0`..`D2` for the next step | 10 | 24 | no limit of its own |
| Recovery | `ACK` edge | `REQ` edge of the next step in the same frame | 40 | 70 | 1000 |
| Start | call of `transact` | first `REQ` edge | none | none | 100,000 |
| Finish | `ACK` edge of the closing step | return of `transact` | 0 | none | see below |

The listener gives up if the maximum of the recovery or start time passes without the `REQ` edge. Setup and hold have no limit of their own, but together they must fit into the recovery time (in step 1, setup must fit into the start time). The acknowledge time can differ from step to step.

**Total waiting time.** Over any ten successive exchanges, all start times and all finish times added together must not exceed 600,000 ticks. A single start time may still be as long as 100,000. Acknowledge times, recovery times and the pauses between the return of `transact` and its next call do not count towards this total.

## 4. Coding

**Moves.** The move of a step is `(P of this step - P of the step before) mod 8`. The position before step 1 is 0.

**Characters.** The contents of a frame are characters with values 0 to 35. A character `c` takes two steps, each carrying one base-6 digit, the high digit first: `h = c div 6`, then `l = c mod 6`. A digit `g` is sent as the move `g + 1`, so moves inside characters are 1 to 6.

- Characters 0 to 31 are **quintets** (5 bits of data).
- Characters 32 to 35 name the message type. They occur only as the first character of a frame.

**Numbers of more than one quintet** are sent with the least significant quintet first.

## 5. Frame

| Part | Steps | Contents |
|---|---|---|
| Opening step | 1 | a move of 7, so position 7 |
| Type | 2 | character 32, 33, 34 or 35 |
| Flags | 2 | quintet `tally + 8*urgent` |
| Body | 2 per quintet | depends on the type, see below |
| Check | 4 | two quintets, see section 6 |
| Closing step | 1 | position 0, whatever the move is (0 is possible) |

The next character follows directly on the previous one. With `n` characters in total (type, flags, body and check), a frame has `2n + 2` steps. This is always even, so `REQ` and `ACK` end at 0.

`tally` is the number of the exchange modulo 8. The first exchange after setup has number 0, the next one 1, and so on. All message types share this count.

| Type | Message | Body, in this order |
|---|---|---|
| 32 | `beacon`: the station is alive | station (2 quintets) |
| 33 | `sample`: one precise reading | channel (1), value (4 quintets, 20-bit two's complement) |
| 34 | `series`: a run of coarse readings | channel (1), number of values (1), then the values in list order (2 quintets each) |
| 35 | `note`: a short text | number of letters (1), then the letters in text order (1 quintet each) |

Letters are coded `A` = 0 to `Z` = 25, space = 26, `.` = 27, `,` = 28, `-` = 29, `/` = 30, `?` = 31.

Example of a negative value: -3 is 1048573 in 20-bit two's complement and is sent as the quintets 29, 31, 31, 31.

## 6. Check
The check is a 10-bit number `S`. It starts at 341 in every frame. For each character `c` in the order sent, from the type to the last one of the body:

    X = S xor c
    Y = (45 * X + 7) mod 1024
    S = 32 * (Y mod 32) + (Y div 32)        (the two halves of Y change places)

The opening step is not included. The final `S` is sent as two quintets, `S mod 32` first, then `S div 32`.

Worked example, for the characters 32, 8, 5, 22:

| c | S before | X | Y | S after |
|---|---|---|---|---|
| 32 | 341 | 373 | 408 | 780 |
| 8 | 780 | 772 | 955 | 893 |
| 5 | 893 | 888 | 31 | 992 |
| 22 | 992 | 1014 | 581 | 178 |

The check is 178 and is sent as the quintets 18, 5.

## 7. The exchange dict
Every dict has these two keys:

- `"kind"`: str, one of `"beacon"`, `"sample"`, `"series"`, `"note"`
- `"urgent"`: int, 0 or 1

The other keys depend on the kind:

| Kind | Key | Value |
|---|---|---|
| `beacon` | `"station"` | int, 0 to 1023 |
| `sample` | `"channel"` | int, 0 to 31 |
| | `"value"` | int, -524288 to 524287 |
| `series` | `"channel"` | int, 0 to 31 |
| | `"values"` | list of 1 to 8 ints, each 0 to 1023 |
| `note` | `"text"` | str of 1 to 16 letters from the table in section 5 |

The tally is not in the dict: the device counts it. The longest frame has 22 characters and 46 steps.

## 8. What the device does
- **`transact` is called:** it sends exactly one frame for this dict. It changes no wire for an exchange before `transact` was called for it.
- **`ACK` has not changed yet:** it waits, with all its wires unchanged, for as long as it takes. The device has no timeout, does not repeat a step and does not abandon a frame.
- **`ACK` edge of the closing step:** the exchange is over. All wires are at 0 and stay there until the next exchange. `transact` returns only after this edge, within the finish time of section 3. Any pause may follow before `transact` is called again.
- **Errors:** there is no error handling. The listener never reports whether the check was right, and it changes `ACK` only to acknowledge a step. Values outside section 7 do not occur.

**Return value**, for every kind of message: a dict with exactly two keys, both plain ints:

- `"steps"`: the number of `ACK` edges in this exchange, which equals the number of steps of the frame
- `"check"`: the check `S` that was sent, 0 to 1023

## 9. One complete exchange
The first exchange after setup, so the tally is 0:

    {"kind": "beacon", "urgent": 1, "station": 709}

Flags: 0 + 8*1 = 8. Station: 709 = 22*32 + 5, so quintets 5, 22. Check: 178 (section 6), so quintets 18, 5.

| Step | Meaning | Digit | Move | P | D2 D1 D0 | `REQ`, then `ACK` |
|---|---|---|---|---|---|---|
| 1 | opening | - | 7 | 7 | 1 1 1 | rise |
| 2 | type 32, high | 5 | 6 | 5 | 1 0 1 | fall |
| 3 | type 32, low | 2 | 3 | 0 | 0 0 0 | rise |
| 4 | flags 8, high | 1 | 2 | 2 | 0 1 0 | fall |
| 5 | flags 8, low | 2 | 3 | 5 | 1 0 1 | rise |
| 6 | station 5, high | 0 | 1 | 6 | 1 1 0 | fall |
| 7 | station 5, low | 5 | 6 | 4 | 1 0 0 | rise |
| 8 | station 22, high | 3 | 4 | 0 | 0 0 0 | fall |
| 9 | station 22, low | 4 | 5 | 5 | 1 0 1 | rise |
| 10 | check 18, high | 3 | 4 | 1 | 0 0 1 | fall |
| 11 | check 18, low | 0 | 1 | 2 | 0 1 0 | rise |
| 12 | check 5, high | 0 | 1 | 3 | 0 1 1 | fall |
| 13 | check 5, low | 5 | 6 | 1 | 0 0 1 | rise |
| 14 | closing | - | - | 0 | 0 0 0 | fall |

With nominal times, the lines change to 7 at tick 0, `REQ` rises at 40 and `ACK` rises at 140. The lines change to 5 at 164, `REQ` falls at 210 (70 after the `ACK` edge, 46 after the lines) and `ACK` falls at 310, and so on.

`transact` returns `{"steps": 14, "check": 178}`.
