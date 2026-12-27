# TENDRIL: link between a dosing controller and a reagent pod

**Purpose.** A laboratory instrument (the **device**, which you build) gives orders to an exchangeable reagent pod (the **pod**). The pod doses liquids, measures, stores a label and keeps a log. It is slow at irregular moments, so there is no fixed bit rate: the device requests every step and the pod acknowledges it. The pod carries out an order only after the device has confirmed the pod's answer.

All times are in ticks (1 tick = 1/60 microsecond) and are measured between edges on the wires. Numbers starting with 0x are hexadecimal.

## 1. Wires

| Name | Kind | Driven by | Idle level | Use |
|---|---|---|---|---|
| GRIP | out | device | 0 | high during an attempt |
| NUDGE | out | device | 0 | each edge, rising or falling, requests one step |
| NOD | in | pod | 0 | each edge acknowledges one step |
| PA | bidir0 | both in turn | rests at 0, released | data, weight 1 |
| PB | bidir0 | both in turn | rests at 0, released | data, weight 2 |

From the end of its setup on, the device holds GRIP and NUDGE at 0 and leaves PA and PB released whenever no attempt is running. There is no ready wire.

## 2. Exchange, attempt, step

The device starts every exchange, once `transact` is called for it. An exchange consists of **1 to 4 attempts**. In an attempt GRIP is high and these steps follow each other without gaps in the numbering:

| Part | Steps | PA, PB driven by |
|---|---|---|
| order | 4 per byte + 6 for the check | device |
| turn | 1 | handed from device to pod |
| answer | 4 per byte + 6 for the check | pod |
| turn back | 1 | handed from pod to device |
| verdict | 2 | device |

A **step** is one edge of NUDGE followed by one edge of NOD. NUDGE does not change again before NOD has answered. The number of steps is always even, so NUDGE and NOD are both 0 again after a complete attempt.

- **Order and verdict steps:** the device drives both PA and PB. They are steady from at least 30 ticks before the NUDGE edge until the NOD edge (or, if NOD never comes, until GRIP falls).
- **Turn step:** the device releases PA and PB at least 20 ticks before the NUDGE edge. The pod starts to drive them, both at 0, no earlier than 10 ticks after the NUDGE edge, and then gives the NOD edge. This step carries no data.
- **Answer steps:** after the NUDGE edge the pod puts the next pair on PA and PB. It is steady from at least 30 ticks before the NOD edge until at least 4 ticks after the next NUDGE edge.
- **Turn back step:** after the NUDGE edge the pod releases PA and PB, at least 20 ticks before its NOD edge. The device drives them again only after this NOD edge. This step carries no data.

The device never drives PA or PB from the NUDGE edge of the turn step to the NOD edge of the turn back step. It starts to drive them no earlier than the rise of GRIP.

## 3. Times

| Time | from | to | min | nominal | max |
|---|---|---|---|---|---|
| Start | GRIP rises | first NUDGE edge | 60 | 120 | 400 |
| Acknowledge (pod) | NUDGE edge | its NOD edge | 40 | 80 | 120 |
| Next step | NOD edge | next NUDGE edge, except the first of the verdict | 40 | 90 | 240 |
| Verdict, lower limit | NOD edge of turn back | first NUDGE edge of the verdict | 40 | 90 | - |
| **Verdict deadline** | last NOD edge of the answer | first NUDGE edge of the verdict | - | - | 540 |
| End | last NOD edge of the verdict | GRIP falls | 40 | 80 | 240 |
| Abandon | NUDGE edge that gets no NOD edge | GRIP falls | 1400 | 1500 | 1700 |
| Clear | GRIP falls | NUDGE is 0, PA and PB released | 0 | 10 | 100 |
| Short pause | GRIP falls | GRIP rises for the next attempt | 400 | 600 | 900 |
| Busy pause (W: note of the answer) | GRIP falls | GRIP rises for the next attempt | 64 x W | 64 x W + 200 | 64 x W + 600 |
| Between exchanges | GRIP falls | GRIP rises for the next exchange | 400 | any | see below |

The verdict deadline includes the turn back step with the pod's acknowledge time. 

**Longest waits before an exchange.** The wait of an exchange is the time from the call of `transact` to the first rise of GRIP in that exchange. Two limits hold together:

- each single wait is at most 150,000 ticks, after that the pod gives up;
- the waits of all exchanges of a run (nine exchanges after one setup) add up to at most 500,000 ticks.

There is no other limit for the length of a run. Pauses between the attempts of one exchange are not part of these waits.

## 4. Coding

- Every message is a row of **pairs**; one step carries one pair, a number p from 0 to 3.
- **Bytes** are sent in the order given in section 5, each as four pairs, the least significant pair first: p = bits 1..0, then bits 3..2, bits 5..4, bits 7..6. The higher bit of a pair has weight 2.
- **Numbers of 16 bits** are sent as two bytes, the low byte first.
- **Line state.** The wires do not show p itself but the running sum. The line state is L = PA + 2 x PB, and in every step L = (previous L + p) mod 4. "Previous L" is 0 for the first pair of the order, for the first pair of the answer and for the first pair of the verdict. So the receiver finds p = (L - previous L) mod 4.

## 5. Messages

**Order** (device to pod): head, count, arguments, check.

- head: bits 7..4 are the **tag**, bits 3..0 are the **kind**.
- count: bits 7..4 are the number of the attempt minus 1 (0 to 3), bits 3..0 are the number of argument bytes.
- The tag is 9 in the first exchange after setup and grows by 1 with every exchange; 0 follows 15. It is the same in all attempts of an exchange.

| Kind | Code | Argument bytes | Data bytes in the answer |
|---|---|---|---|
| dose | 0x6 | channel, volume (16 bits) | 2: volume left (16 bits, unsigned) |
| sense | 0x9 | channel | 4: temperature (16 bits, two's complement), then pressure (16 bits, unsigned) |
| label | 0x3 | the characters of the text, first one first, as ASCII codes | none |
| log | 0xC | start, number of entries | as many bytes as entries were asked for |

**Answer** (pod to device): status, note, data bytes, check.

- status: bits 7..4 are the **code**, bits 3..0 repeat the tag of the order.
- The number of data bytes depends only on the order, never on the code. In all answers but DONE they have no meaning.

| Code | Name | Meaning of the note |
|---|---|---|
| 0x5 | DONE | supply level, 0 to 255 |
| 0xA | BUSY | W, the length of the busy pause, 8 to 60 |
| 0x9 | DENY | reason, 0 to 255 |
| 0x6 | GARBLED (the pod did not understand the order) | none, any value |

**Verdict** (device to pod): two pairs, v and 3 - v. v is 1 for **KEEP**, 2 for **AGAIN**, 0 for **QUIT**. There is no check.

## 6. Check

The check has 12 bits: polynomial x^12 + x^10 + x^8 + x^7 + x^5 + x^4 + x^3 + 1 (0x5B9 without the x^12). It covers all bytes of the message before it. For each byte, **bit 0 first** up to bit 7:

    f = (bit 11 of R) xor (data bit)
    R = (R shifted left by 1) and 0xFFF
    if f is 1: R = R xor 0x5B9

R is not inverted or changed at the end. **Start value:** 0x6D2 for an order. For an answer it is the check of the order that is being answered, so an answer fits only its own order.

The check is sent **bit 11 first**, as six pairs: the first pair is bit 11 with weight 1 and bit 10 with weight 2, then bits 9 and 8, and so on to bits 1 and 0.

Example: the bytes 0x93, 0x01, 0x4B with start value 0x6D2 give R = 0xD83 after the first byte, 0x3D5 after the second and 0x9E9 at the end. Its pairs are 1, 2, 3, 1, 1, 2.

## 7. What the device does with an answer

The first line that fits applies:

| Answer | Verdict in attempts 1 to 3 | Verdict in attempt 4 | Then |
|---|---|---|---|
| check is wrong | AGAIN | QUIT | attempt has failed, short pause |
| tag is not that of the order | AGAIN | QUIT | attempt has failed, short pause |
| DONE | KEEP | KEEP | exchange is over: "done" |
| DENY | QUIT | QUIT | exchange is over: "denied", no repeat |
| BUSY | AGAIN | QUIT | attempt has failed, busy pause |
| GARBLED | AGAIN | QUIT | attempt has failed, short pause |
| any other code | AGAIN | QUIT | attempt has failed, short pause |

The first two lines apply to every code. A DENY or BUSY with a wrong check or a foreign tag is therefore a failed attempt like any other: a DENY does not end the exchange, and the note of a BUSY is not used, so the short pause follows.

The result "done" or "denied" counts only when both steps of the verdict have been acknowledged.

**Missing acknowledge.** If the NOD edge of any step, of whatever part, does not come, the device abandons the attempt: it lets GRIP fall within the time "Abandon" and after that (or at the same moment) brings NUDGE to 0 and releases PA and PB within the time "Clear". NUDGE does not change before GRIP falls. The attempt has failed, whatever was received in it, and the short pause follows. This includes both steps of the verdict: if one of them is not acknowledged, a DONE or DENY is void and the order is repeated (or, in attempt 4, the exchange is "lost"), and after a BUSY the short pause applies, not the busy pause. The pod brings NOD back to 0 and releases PA and PB within 100 ticks after GRIP has fallen; this NOD edge acknowledges nothing.

**Repeating.** After a failed attempt 1, 2 or 3 the device repeats the whole order after the pause, with the same tag and the new attempt number (and so with a new check). All kinds of failure count together. After a failed attempt 4 the exchange is over: "lost". No further attempt follows a finished exchange.

NOD never changes in any other way than described here, and never later than 120 ticks after the NUDGE edge.

## 8. Exchange dict and return value

| `kind` (str) | Other keys |
|---|---|
| `"dose"` | `channel`: int 0 to 7; `volume`: int 1 to 65535 |
| `"sense"` | `channel`: int 0 to 7 |
| `"label"` | `text`: str of 1 to 8 characters with codes 0x20 to 0x7E |
| `"log"` | `start`: int 0 to 255; `count`: int 1 to 8 |

`transact` returns after GRIP has fallen for the last time in the exchange. It always returns a dict with exactly these four keys:

| Case | `result` | `tries` | `note` | `data` |
|---|---|---|---|---|
| done | `"done"` | attempts made, 1 to 4 | supply level, int | see below |
| denied | `"denied"` | attempts made, 1 to 4 | reason, int | None |
| lost | `"lost"` | 4 | None | None |

`tries` counts all attempts of this exchange, the last one and the failed ones included. `data` for "done": dose: volume left, int 0 to 65535. sense: list `[temperature, pressure]`, temperature from -32768 to 32767, pressure from 0 to 65535. label: None. log: list of the received bytes as int, in the order received.

## 9. A complete exchange

First exchange after setup: `{"kind": "label", "text": "K"}`. The tag is 9.

1. GRIP rises. The device drives PA and PB with the first line state; about 120 ticks after the rise NUDGE rises.
2. Order: bytes 0x93, 0x01, 0x4B, check 0x9E9, 18 steps.
   Pairs: 3 0 1 2, 1 0 0 0, 3 2 0 1, check 1 2 3 1 1 2.
   Line states L: 3 3 0 2, 3 3 3 3, 2 0 0 1, 2 0 3 0 1 3.
3. Turn: the device releases PA and PB, then NUDGE changes; the pod drives both at 0 and NOD changes.
4. Answer: status 0x59 (DONE, tag 9), note 0xB4 (supply level 180), no data, check 0x835 (start value 0x9E9), 14 steps.
   Pairs: 1 2 1 1, 0 1 3 2, check 1 0 0 3 2 2.
   Line states L: 1 3 0 1, 1 2 1 3, 0 0 0 3 1 3.
5. Turn back: NUDGE changes, the pod releases PA and PB, NOD changes.
6. Verdict KEEP: pairs 1 2, line states 1 3. The NUDGE edge of the first one comes at most 540 ticks after the last NOD edge of the answer.
7. After the last NOD edge (36 steps, NUDGE and NOD are 0) the device releases PA and PB, and GRIP falls about 80 ticks after that edge.

`transact` returns `{"result": "done", "tries": 1, "note": 180, "data": None}`.

Had the answer been BUSY with note 20, the verdict would have been AGAIN (pairs 2 1, line states 2 3). GRIP would have risen again 1280 to 1880 ticks after it fell, and the second order would have begun with the bytes 0x93, 0x11, 0x4B.
