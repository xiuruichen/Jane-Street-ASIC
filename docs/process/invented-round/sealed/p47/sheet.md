# Hearthline: one-wire link between a kiln controller and its heater tiles

## 1. Purpose
A kiln controller (the **peer**) talks to a heater tile (the **device**) over one shared wire. It reads the tile's four temperature channels, sets or nudges its power setpoint and surveys which channels are hot. The peer starts every exchange with one request. The device checks it, decides, and answers with one reply, or stays silent.

All times are in ticks; 60 ticks are 1 microsecond. Numbers with `0x` are hexadecimal. "XOR" of bits is 1 if an odd number of them is 1.

## 2. Wires

| Name | Kind | Driven by | Idle level |
|---|---|---|---|
| `LINE` | `bidir0` | peer during a request, device during a reply | 0; it rests at 0 while nobody drives it |
| `READY` | `out` | device, always | 0 |

From the end of its setup on, the device does not drive `LINE` except as section 7 allows.

**READY.** The device raises `READY` only after `transact` was called for the next exchange and all values of that exchange are loaded. The peer gives up if `READY` is not high 40,000 ticks after the call. The peer sends the first edge of the request 100 ticks or more after `READY` rose. `READY` stays high until that first edge, goes low at most 400 ticks after it, and stays low until `transact` is called for the next exchange. So it rises once and falls once per exchange.

## 3. Coding on LINE
Both directions use the same coding. A message is a **flare** (start mark), then N **cells** without gaps, then a **closing edge**.

- **Flare:** from rest (0), `LINE` rises, stays high, falls, stays low, and rises again. This last rising edge is the opening edge of the first cell.
- **Cell:** carries two bits, `a` then `b`. `LINE` always changes level at the start of a cell (the *opening edge*). It changes level again at 60 ticks if `a` = 1, and at 120 ticks if `b` = 1. If a bit is 0, there is no edge at its place. Only the edges carry information, not the levels.
- The opening edge of the next cell comes 180 ticks after the opening edge of this one. After the last cell, the closing edge takes that place. The check rule makes the closing edge of every intact message a falling edge, so `LINE` ends at 0.

| Time | min | nominal | max | measured |
|---|---|---|---|---|
| flare high, request | 352 | 360 | 368 | first rising edge to falling edge |
| flare high, reply | 232 | 240 | 248 | first rising edge to falling edge |
| flare low, both | 112 | 120 | 128 | that falling edge to the first opening edge |
| edge for `a` = 1 | 52 | 60 | 68 | from the opening edge of the same cell |
| edge for `b` = 1 | 112 | 120 | 128 | from the opening edge of the same cell |
| next opening edge, or closing edge | 172 | 180 | 188 | from the opening edge of the cell before |

These limits hold for the peer and the device. Deviations of successive cells can add up over a message; each cell is measured only from its own opening edge.

## 4. Message layout
A message has n data bytes B0 ... B(n-1), then the seam byte S. Each of these n+1 bytes is sent as five cells: `b7 b6`, `b5 b4`, `b3 b2`, `b1 b0` (most significant bit first), then its **guard pair** `g1 g0`. After the guard pair of S comes one last cell, the **knot** `k1 k0`. The left bit of each pair is `a`. Hence N = 5(n+1) + 1 cells. 16-bit values are sent high byte first.

**Request**

| Byte | Content |
|---|---|
| B0 | bits 7-6: type; bits 5-0: address. 0 to 62 is one tile, 63 is all tiles (broadcast) |
| B1 | ticket, 0 to 255 |
| B2 ... | argument, see below |

| Type | Name | Argument | n | N |
|---|---|---|---|---|
| 0 | READ | 1 byte: channel 0 to 3 | 3 | 21 |
| 1 | SET | 2 bytes: target, 0 to 65535 | 4 | 26 |
| 2 | NUDGE | 1 byte: delta, two's complement, -128 to 127 | 3 | 21 |
| 3 | SURVEY | 2 bytes: threshold, 0 to 65535 | 4 | 26 |

**Reply**

| Byte | Content |
|---|---|
| B0 | bits 7-6: outcome (0 DONE, 1 LIMITED, 2 REFUSED); bits 5-0: the device's own address |
| B1 | ticket of the request |
| B2, B3 | to READ, SET, NUDGE: value, 16 bits (n = 4, N = 26) |
| B2, B3, B4 | to SURVEY: mask, then value, 16 bits (n = 5, N = 31) |

## 5. Check rule (parity bits)
1. **Seam.** S is the XOR of all data bytes, where byte Bi is first rotated left by i places within its 8 bits.
2. **Guard pairs.** For each byte X in the order sent (B0 ... B(n-1), S), with `p1 p0` being the guard pair of the byte before:
   - g1 = b7 ^ b6 ^ b4 ^ b3 ^ b1 ^ b0 ^ p0 (the bits of X under mask 0xDB, and p0)
   - g0 = b6 ^ b5 ^ b3 ^ b2 ^ b0 ^ p1 (the bits of X under mask 0x6D, and p1)

   For B0, use `p1 p0` = `1 0` in a request and `0 1` in a reply.
3. **Knot.** k1 is the XOR of all 2(n+1) guard bits. k0 is chosen so that the number of 1 bits in all N cells, k0 included, is odd if N is even, and even if N is odd.

**Worked example (request):** SET, address 21, ticket 0x5A, target 800 = 0x0320. Data bytes: 55 5A 03 20, n = 4, N = 26.

- Seam: 0x55 ^ 0xB4 ^ 0x0C ^ 0x01 = 0xEC.

| Byte | four cells | parity under 0xDB, 0x6D | p1 p0 | g1 g0 |
|---|---|---|---|---|
| 0x55 | 01 01 01 01 | 1, 1 | 1 0 | 1 0 |
| 0x5A | 01 01 10 10 | 0, 0 | 1 0 | 0 1 |
| 0x03 | 00 00 00 11 | 0, 1 | 0 1 | 1 1 |
| 0x20 | 00 10 00 00 | 0, 1 | 1 1 | 1 0 |
| 0xEC | 11 10 11 00 | 1, 0 | 1 0 | 1 1 |

- Knot: seven guard bits are 1, so k1 = 1. The bytes hold 16 ones, the guards 7 and k1 one, together 24. N is even, so the total must be odd: k0 = 1. Knot = 1 1.

## 6. What the device does with a request
Judge the request in this order.

1. **Damaged:** the seam, any guard pair or the knot is wrong, or the closing edge is rising, or the request breaks off. Each of these alone is enough, even a single wrong check bit (g1, g0, k1 or k0) with everything else right. A wrong k0 and a rising closing edge always occur together. The device stays silent and changes nothing. This comes before any look at the address: a damaged request with a foreign address is damaged, not foreign.
2. **Foreign:** intact, but the address is neither the device's own nor 63. The device stays silent and changes nothing.
3. **Broadcast:** intact, address 63. The device carries the request out as below but stays silent. The peer broadcasts only SET and NUDGE.
4. **Own:** intact, own address. The device carries it out and replies.

| Type | Case | Outcome | Value in the reply | Setpoint afterwards |
|---|---|---|---|---|
| READ | always | DONE | reading of the channel | unchanged |
| SET | target <= ceiling | DONE | target | target |
| SET | target > ceiling | REFUSED | ceiling | unchanged |
| NUDGE | 0 <= setpoint + delta <= ceiling | DONE | setpoint + delta | setpoint + delta |
| NUDGE | setpoint + delta < 0 | LIMITED | 0 | 0 |
| NUDGE | setpoint + delta > ceiling | LIMITED | ceiling | ceiling |
| SURVEY | always | DONE | highest of the four readings | unchanged |

SURVEY mask: bit i (i = 0 to 3) is 1 if reading i >= threshold; bits 7 to 4 are 0.

**How damaged requests look.** The first cell (the type) is never damaged, and all edges keep the times of section 3. There are three forms:

- Wrong bits, but all N cells and a falling closing edge.
- Wrong bits, all N cells, and a rising closing edge. The peer then holds `LINE` high for 112 to 128 ticks (nominal 120) and lets it fall.
- Broken off: at the end of some cell before the last, the peer lets go of `LINE`. It falls to 0 there if it was high, stays 0 if it was low, and no further edge follows.

A silent exchange is over when `LINE` has been low for 300 ticks after the last edge of the request. Every request is a new exchange; the peer does not repeat a request by itself.

## 7. Handover and reply time
E is the closing edge of an intact request; C is the closing edge of the reply.

| Time | min | nominal | max | measured |
|---|---|---|---|---|
| peer lets go of `LINE` (it holds it at 0 until then) | 20 | 60 | 100 | from E |
| device starts to drive `LINE` (at 0, or directly with the flare) | 120 | - | - | from E |
| **first rising edge of the reply** | 160 | 300 | 480 | from E |
| device lets go of `LINE` (it holds it at 0 until then) | 20 | 50 | 100 | from C |

The device drives `LINE` without a break from its start until it lets go, once per reply. In a silent exchange it does not drive `LINE` at all, not even at 0. `LINE` has no edges other than those of the request and the reply.

## 8. Exchange dict and return value
`transact` gets a dict with exactly these keys. The values can differ in every exchange; nothing is carried over from the exchange before.

| Key | Value |
|---|---|
| `"address"` | int, 0 to 62: the device's own address |
| `"readings"` | list of 4 ints, 0 to 65535: channels 0 to 3 |
| `"setpoint"` | int, 0 to ceiling: setpoint before the exchange |
| `"ceiling"` | int, 0 to 60000: highest setpoint allowed |

`transact` returns when the exchange is over, never earlier: after the device has let go of `LINE`, or, in a silent exchange (broadcast, foreign, damaged), once `LINE` has been low for 300 ticks after the last edge of the request. It always returns a dict with exactly these keys:

| Key | own request | broadcast | foreign | damaged |
|---|---|---|---|---|
| `"event"` (str) | `"answered"` | `"broadcast"` | `"foreign"` | `"damaged"` |
| `"type"` | int 0 to 3 | int 0 to 3 | None | None |
| `"ticket"` | int 0 to 255 | int 0 to 255 | None | None |
| `"argument"` | int | int | None | None |
| `"setpoint"` | setpoint afterwards | setpoint afterwards | as in the dict | as in the dict |

`"argument"` is the channel, target, delta (signed, -128 to 127) or threshold as received. A refused or limited request to the own address is also `"answered"`.

## 9. One complete exchange, nominal times
Dict: `{"address": 21, "readings": [300, 310, 290, 305], "setpoint": 500, "ceiling": 1000}`. The device loads it and raises `READY`. The peer sends the request of section 5. Tick 0 is its first edge.

| Tick | Event |
|---|---|
| 0 | peer raises `LINE`: flare. `READY` falls by tick 400 |
| 360 | `LINE` falls |
| 480 | `LINE` rises: first cell, bits 0 1. It falls at 600 (`b` = 1) |
| 660 | `LINE` rises: second cell, bits 0 1; and so on for 26 cells |
| 5160 | closing edge E, falling |
| 5220 | peer lets go of `LINE` |
| 5300 | device starts to drive `LINE` at 0 |
| 5460 | device raises `LINE`: flare of the reply |
| 5700 | `LINE` falls |
| 5820 | first of the 26 cells of the reply |
| 10500 | closing edge C, falling |
| 10550 | device lets go of `LINE` |

The target 800 is not above the ceiling 1000, so the outcome is DONE with value 800. Reply data bytes: 15 5A 03 20. Seam: 0x15 ^ 0xB4 ^ 0x0C ^ 0x01 = 0xAC. The cells are:

| Part | data cells | guard pair |
|---|---|---|
| 0x15 | 00 01 01 01 | 10 |
| 0x5A | 01 01 10 10 | 01 |
| 0x03 | 00 00 00 11 | 11 |
| 0x20 | 00 10 00 00 | 10 |
| 0xAC (seam) | 10 10 11 00 | 00 |
| knot | | 11 |

`transact` returns `{"event": "answered", "type": 1, "ticket": 90, "argument": 800, "setpoint": 800}`.
