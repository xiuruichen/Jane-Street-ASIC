# HOPLINK: ordering link for a micro-dosing head

## 1. Purpose
A controller (**the device**, which you build) orders single shots of liquid from a dosing head (**the head**, on the other side of the wires). A shot must never be fired against too much back pressure, and never twice. So the head first *offers* a shot and states the load it expects; the controller compares this with a limit that only it knows, and at once releases or drops the shot. The head then reports what it delivered.

All times are in ticks (60 ticks = 1 microsecond). All numbers are decimal unless they begin with 0x.

## 2. Wires

| Name | Kind | Driven by | Idle level |
|---|---|---|---|
| D0, D1, D2 | out | device, always | 0 |
| H0, H1, H2 | in | head, always | 0 |

The D wires carry frames from the device to the head, the H wires frames from the head to the device. There is no clock wire and no ready wire. D wires are at 0 from the end of the device's setup on, whenever the device is not sending a frame.

## 3. States and symbols
The three wires of one direction form a **state** from 0 to 7: `state = 4*X2 + 2*X1 + X0` (X is D or H). Between frames the state is 0.

A **symbol** is one change of state. Its meaning is the **step** `(new state - old state) mod 8`:

| Step | Meaning |
|---|---|
| 1, 2, 3, 4 | data: the bit pair 0, 1, 2, 3 (pair = step - 1) |
| 5 | Head mark; only as the first symbol of a frame (so it always leads from state 0 to state 5) |
| 6 | Tail mark, from every state except 2 |
| 7 | Tail mark, from state 2 only (it leads to state 1) |

The symbol after the Tail mark is **Home**: the state goes to 0, whatever step that is. The Tail mark never leads to state 0, so Home is always a real change. State 0 may also occur in the middle of a frame; there it is an ordinary state.

**Bytes:** each byte is sent as four bit pairs, the least significant pair first (bits 1-0, then 3-2, 5-4, 7-6). In a pair, the higher bit has the value 2. Numbers of 16 bits are sent high byte first.

**Frame:** Head mark, the bytes of the message (kind byte first), the check byte, Tail mark, Home.

## 4. Times
The "first edge" and "last edge" of a symbol are the first and last wire edge that belong to that change of state. A wire changes at most once in a symbol. The "last edge of a frame" is the last edge of its Home symbol.

| Time | Min | Nominal | Max | Measured |
|---|---|---|---|---|
| Symbol interval, device sends | 56 | 64 | 72 | first edge of a symbol to first edge of the next one, Head to Home |
| Symbol interval, head sends | 52 | 64 | 80 | the same |
| Skew, device sends | 0 | 0 | 8 | first edge to last edge of the same symbol |
| Skew, head sends | 0 | 4 | 8 | the same |
| Answer delay of the head | 100 | 300 | 600 | last edge of the device's frame to first edge of the head's frame |
| **Reaction of the device** (GO, DROP, AGAIN) | 20 | 70 | 120 | last edge of the head's frame to first edge of the device's frame |
| **Repetition of ORDER after silence** | 800 | 900 | 1000 | last edge of the device's first ORDER to first edge of the second ORDER |

During the skew the wires pass through states that mean nothing.

If the head has not begun a frame 600 ticks after the last edge of a device frame that calls for an answer, it is **silent**: it will not answer that frame any more.

**Start of an exchange.** The device sends the first ORDER of an exchange only after `transact` was called for it. Two limits hold, and both must be kept:
- *Each exchange:* the first edge of the ORDER comes at most 100,000 ticks after that call.
- *Whole run:* a run has 12 exchanges. From the end of the device's setup to the return of the last `transact`, it takes at most 1,190,000 ticks, all waiting and all pauses included.

The second limit means that not every exchange can use the full 100,000 ticks. An exchange takes less than 12,000 ticks from the first edge of its ORDER until it is over. So with an average of 80,000 ticks from call to ORDER, more than 80,000 ticks are left for all pauses together. Within the limit for the whole run, a pause between exchanges may have any length.

## 5. Messages
The check byte follows the bytes listed here.

| Message | From | Kind byte | Further bytes |
|---|---|---|---|
| ORDER | device | 0x1D | place, dose high, dose low |
| AGAIN | device | 0x2E | none |
| GO | device | 0x47 | ticket, margin |
| DROP | device | 0x78 | ticket, excess high, excess low |
| OFFER | head | 0x93 | ticket, load high, load low |
| REFUSE | head | 0xA5 | reason |
| REPORT | head | 0xC6 | ticket, delivered high, delivered low, temp |

- **place** = 16 * grade + chamber. **dose**: 16 bits.
- **ticket**: 0 to 255, chosen by the head. GO and DROP return the ticket of the OFFER.
- **load**: 16 bits, 0 to 65535, expected back pressure.
- **margin** = floor((limit - load) / 256). **excess** = load - limit, 16 bits.
- **reason**: 0 to 255. **delivered**: 16 bits. **temp**: signed, 8-bit two's complement, -128 to 127.

## 6. Check byte
Let b1 ... bn be the bytes of the message, kind byte first, without the check byte. With a **seed**:

    W = (seed + 3*b1 + 5*b2 + 7*b3 + 9*b4 + 11*b5 + ...) mod 251      weight of bi: 2*i + 1
    check byte = 250 - W

The seed ties a frame to the one before it:

| Frame | Seed |
|---|---|
| ORDER (first and repeated) | 90 |
| OFFER, REFUSE | check byte of the device frame it answers (ORDER or AGAIN) |
| AGAIN | check byte of the ORDER |
| GO, DROP | check byte of the OFFER |
| REPORT | check byte of the GO |

**Example:** ORDER with chamber 7, grade 2, dose 1500 has the bytes 0x1D 0x27 0x05 0xDC = 29, 39, 5, 220.
90 + 3\*29 + 5\*39 + 7\*5 + 9\*220 = 90 + 87 + 195 + 35 + 1980 = 2387. 2387 mod 251 = 128. Check byte = 250 - 128 = 122 = 0x7A.

## 7. Rules of the exchange
**Damage.** A frame of the head is *sound* if its check byte is right, its kind is one that is due at that point (OFFER or REFUSE after ORDER and AGAIN; REPORT after GO), it has the number of bytes of that kind and, for a REPORT, its ticket is that of the OFFER. Every other frame is *damaged*. Damage can alter bit pairs, but marks, Home, the number of symbols and the times stay as described: a frame that has begun is always completed.

1. The device sends ORDER and waits for the answer.
2. **Failed answers.** The device makes one second attempt per exchange, no more.
   - Silence after the first ORDER: the device sends the same ORDER again (time: section 4) and waits again.
   - Damaged answer to the first ORDER: the device sends AGAIN within its reaction time and waits again. The head then sends its answer anew, with the new seed.
   - Silence or a damaged answer after the second attempt (repeated ORDER or AGAIN): the device sends nothing more. The exchange is over: `"silent"` if the last attempt met silence, `"garbled"` if it met a damaged answer.
   - A sound answer to the second attempt is treated exactly like a sound answer to the first ORDER: rules 3, 4 and 5 apply unchanged, the comparison with the limit included. Only `"tries"` differs: it is 2.
3. **REFUSE** (sound): the device sends nothing more. The exchange is over: `"refused"`.
4. **OFFER** (sound), within the reaction time:
   - load greater than limit: the device sends DROP. The head does not answer it. The exchange is over: `"dropped"`.
   - load less than or equal to limit: the device sends GO and waits for the REPORT.
5. **After GO** the device sends nothing more in this exchange, whatever happens.
   - Sound REPORT: `"done"`.
   - Silence or a damaged REPORT: `"unsure"`.

The device sends nothing except the frames named here. In particular it sends nothing between the last edge of its own frame and the last edge of the head's answer. `transact` returns once the exchange is over on the wires; after silence that is when the head can no longer answer.

## 8. Exchange dict (given to `transact`)

| Key | Range |
|---|---|
| `"chamber"` | int, 0 to 11 |
| `"grade"` | int, 0 to 3 |
| `"dose"` | int, 1 to 50000 |
| `"limit"` | int, 1000 to 60000; never sent |

## 9. Return value of `transact`
Always a dict with exactly these seven keys. Values are plain int, str or None.

| Key | Value |
|---|---|
| `"status"` | `"done"`, `"dropped"`, `"refused"`, `"silent"`, `"garbled"` or `"unsure"` |
| `"tries"` | 1, or 2 if the device made a second attempt (repeated ORDER or AGAIN) |
| `"ticket"` | ticket of the sound OFFER, for done, dropped, unsure; otherwise None |
| `"load"` | load of the sound OFFER, for done, dropped, unsure; otherwise None |
| `"reason"` | reason of the REFUSE, for refused; otherwise None |
| `"delivered"` | from the REPORT, for done; otherwise None |
| `"temp"` | from the REPORT, as a signed number, for done; otherwise None |

Nothing from a damaged frame is ever returned.

## 10. A complete exchange
`transact` gets `{"chamber": 7, "grade": 2, "dose": 1500, "limit": 20000}`. States are listed as Head | bytes | Tail | Home, starting from state 0.

1. Device, **ORDER**: 1D 27 05 DC, check 7A
   `5 | 7 3 5 6 | 2 4 7 0 | 2 4 5 6 | 7 3 5 1 | 4 7 3 5 | 3 | 0`
2. Head, 100 to 600 ticks later, **OFFER**: ticket 94, load 12000: 93 5E 2E E0, seed 122, check 8E
   `5 | 1 2 4 7 | 2 6 0 2 | 5 1 4 5 | 6 7 2 6 | 1 5 6 1 | 7 | 0`
3. 12000 <= 20000, margin = floor(8000 / 256) = 31. Device, 20 to 120 ticks later, **GO**: 47 5E 1F, seed 142, check D4
   `5 | 1 3 4 6 | 1 5 7 1 | 5 1 3 4 | 5 7 1 5 | 3 | 0`
4. Head, 100 to 600 ticks later, **REPORT**: ticket 94, delivered 1498, temp -7: C6 5E 05 DA F9, seed 212, check 0B
   `5 | 0 2 3 7 | 2 6 0 2 | 4 6 7 0 | 3 6 0 4 | 6 1 5 1 | 5 0 1 2 | 1 | 0` (Tail from state 2: step 7)

`transact` returns
`{"status": "done", "tries": 1, "ticket": 94, "load": 12000, "reason": None, "delivered": 1498, "temp": -7}`.
