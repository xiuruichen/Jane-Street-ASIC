# PLEDGE: a dosing link between a controller and a reagent cartridge

**Purpose.** A controller (the **device**, which you build) orders a dose from a smart cartridge (the **peer**). The cartridge does not simply obey. It answers with an offer: how much it can really give, and how long that takes. The controller accepts or declines at once. Nothing is dispensed without an accepted offer, and an order is never placed twice by accident.

One tick is 1/60 µs. All times are in ticks. Numbers with `0x` are hexadecimal.

## 1. Wires

| Name | Kind | Driven by | Idle level |
|---|---|---|---|
| CK | `out` | device only, always | 0 |
| DQ | `bidir0` | both in turn, never both at once | 0 (nobody drives it) |

The device drives DQ only for its own frames, as given in section 4. CK moves only during frames, those of the device and those of the peer. There is no ready wire.

## 2. Bytes, bits and hinges

The device makes the clock for frames in both directions. **Every edge of CK carries one bit**, which is the level of DQ at that edge. A byte takes five pulses of CK (ten edges, starting with a rise):

| Pulse | 1 | 2 | 3 | 4 | 5 (hinge) |
|---|---|---|---|---|---|
| rise carries | b7 | b6 | b5 | b4 | E |
| fall carries | b0 | b1 | b2 | b3 | not E |

b7 is the most significant bit. So the order on the wire is b7 b0 b6 b1 b5 b2 b4 b3 E /E. E is 1 after the last byte of a frame and 0 after every other byte. A hinge whose two bits are equal is **broken**.

The bytes of a frame follow each other without a pause. A frame has no other start or end mark. Its last edge is the fall in the hinge of its last byte. All 16-bit numbers, the check field included, are sent low byte first.

## 3. Frames

Every frame is: kind (1 byte), tag (1 byte), fields, check (2 bytes).

| Frame | From | Kind | Fields after the tag | Bytes in all |
|---|---|---|---|---|
| ASK | device | 0x35 | well (1), amount (2) | 7 |
| repeated ASK | device | 0x36 | the same as in the ASK | 7 |
| AGAIN | device | 0x17 | none | 4 |
| SEAL | device | 0x5A | key (2) | 6 |
| DROP | device | 0x69 | cause (1) | 5 |
| OFFER | peer | 0xB4 | amount (2), wait (2), token (2) | 10 |
| REFUSE | peer | 0x8D | reason (1) | 5 |
| RECEIPT | peer | 0xE2 | given (2), left (2) | 8 |

- **tag**: from the exchange dict. The peer returns the same tag in its frames.
- **key** = (token + amount of the OFFER) mod 65536.
- **cause**: 1 = the offered amount is too small, 2 = the wait is too long, 3 = both.
- All fields of the peer can have any value that fits their size.

**Check field.** A 16-bit register is set to **0x51E7 for frames of the device** and to **0xAE18 for frames of the peer**. All bytes from the kind to the last field go through it, bit by bit **in the order on the wire** (b7 b0 b6 b1 b5 b2 b4 b3). Hinge bits are left out. For each bit: x = top bit of the register XOR the bit; shift the register left by one, with 0 coming in, and keep 16 bits; if x is 1, XOR the register with **0x0163** (polynomial x^16 + x^8 + x^6 + x^5 + x + 1). The final register is the check field. It is not inverted.

*Example:* AGAIN with tag 0x4C. Byte 0x17 is fed in as 0 1 0 1 0 1 1 0, byte 0x4C as 0 0 1 0 0 1 0 1. The register goes 0x51E7 → 0xE129 (after 0x17) → 0xC5CC (after 0x4C). The frame is `17 4C CC C5`.

## 4. Times

| | What | From → to | min | nominal | max |
|---|---|---|---|---|---|
| T1 | clock level, high or low, in every frame of both directions | edge of CK → next edge of CK in the same frame | 50 | 60 | 70 |
| T2 | DQ steady before an edge (device sends) | last change of DQ → edge of CK | 15 | – | – |
| T3 | DQ steady after an edge (device sends) | edge of CK → next change of DQ | 15 | – | – |
| T4 | device takes DQ | device begins to drive DQ → first rise of its frame | 30 | 60 | 200 |
| T5 | device lets go of DQ | last fall of its frame → DQ no longer driven by the device | 20 | 40 | 60 |
| T6 | peer beckons | last fall of the device's frame → DQ rises, driven by the peer | 200 | 900 | 1800 |
| T7 | device starts the clock for the peer's frame | DQ rises (T6) → first rise of CK | 100 | 200 | 300 |
| T8 | peer changes DQ to the next bit | edge of CK → DQ has the new bit | 6 | 12 | 18 |
| T9 | peer lets go of DQ | last fall of the peer's frame → DQ no longer driven by the peer | 6 | 20 | 40 |
| T10 | device may take DQ after a frame of the peer | last fall of the peer's frame → device begins to drive DQ | 60 | – | – |
| T11 | **reply** (SEAL, DROP, AGAIN) | last fall of the peer's frame → first rise of the reply | 120 | 240 | 420 |
| T12 | repeated ASK after silence | last fall of the ASK → first rise of the repeated ASK | 2400 | 2700 | 3000 |
| T13 | device may take DQ after silence | last fall of the ASK → device begins to drive DQ | 2100 | – | – |
| T14 | quiet time before the next exchange | last edge of CK in an exchange → first rise of the next ASK | 300 | – | – |
| T15 | the same, if the exchange ended in silence | last edge of CK → first rise of the next ASK | 2400 | – | – |

The first bit of a frame of the device is on DQ from T4 on, so T4 is also its time before the first edge.

**Handover to the peer.** After its frame the device lets go of DQ (T5) and holds CK at 0. When the peer has its answer ready, it drives DQ to 1. This is the **beckon**. It is at the same time bit b7 of the kind byte, which is 1 in every frame of the peer: DQ stays 1 until after the first rise of CK, which already carries b7. The device then gives the clock (T7, T1), and the peer puts out one new bit after each edge (T8).

**Silence.** If the peer has not raised DQ 1800 ticks after the last fall of the device's frame, it will not answer that frame. CK must not move while the device waits for the beckon.

**End of a peer's frame.** The device stops the clock with CK at 0 after the first hinge that has E = 1 or is broken. If neither has come, it stops after the hinge of the 10th byte. The fall of that hinge is the last fall of the peer's frame for T9, T10, T11 and T14.

## 5. The exchange

A frame of the peer is **good** if all of these hold; otherwise it is **damaged**:
no hinge is broken; it ended with E = 1 within 10 bytes; its kind is expected at this point (OFFER or REFUSE after ASK, repeated ASK and AGAIN; only RECEIPT after SEAL); its number of bytes is right for its kind; its tag is the tag of this exchange; its check field is right.

The kind byte alone says what a frame is, never its length. A frame with any other kind, known or unknown, is damaged even if its length, tag, hinges and check field are all right.

1. The device sends the **ASK** and waits for the beckon.
2. What comes back decides the next step. There is **one second chance** in each exchange, shared by silence and damage:
   - **Good OFFER:** go to 3.
   - **Good REFUSE:** the exchange is over. The device sends nothing more. State `"refused"`.
   - **Silence, second chance not used yet** (this can only be after the ASK): the device sends the **repeated ASK** (T12). The second chance is now used. Do step 2 again.
   - **Damaged frame, second chance not used yet:** the device sends **AGAIN** (T11). The second chance is now used. The peer answers again or stays silent. Do step 2 again.
   - **Silence, second chance used:** the exchange is over, nothing more is sent. State `"silent"`.
   - **Damaged frame, second chance used:** the exchange is over, nothing more is sent. State `"garbled"`.
3. The device compares the OFFER with its limits. It is acceptable if amount ≥ `least` **and** wait ≤ `most`; equal values are acceptable.
   - Not acceptable: the device sends **DROP** with the cause (T11). The peer does not answer it. The exchange is over. State `"declined"`.
   - Acceptable: the device sends **SEAL** with the key (T11) and waits for the beckon of the RECEIPT (T6).
4. After the SEAL:
   - **Good RECEIPT:** the exchange is over, nothing more is sent. State `"done"`.
   - **Silence or a damaged frame:** the exchange is over. The device sends nothing more, whether or not the second chance was used, because the dose may have been given. State `"unsure"`.

An exchange ends in silence (T15) if the last thing the device waited for was a beckon that did not come. In all other cases T14 holds.

## 6. The user's side

The device starts exchange k (k = 0, 1, 2 …) once `transact` is called for it. The peer gives up if the first rise of the ASK does not come within 150,000 ticks after that. There are 12 exchanges in a run.

**Limit for the whole run.** The quiet times of a run may add up to at most **700,000 ticks**. They are: from the end of the device's setup to the first rise of the first ASK; from the last edge of CK in each exchange to the first rise of the next ASK; and from the last edge of CK in the last exchange to the return of `transact`. The pauses of the user between two calls of `transact` are part of these times. So a single exchange may start as late as 150,000 ticks after its call, but not all twelve.

**Exchange dict** (all plain integers):

| Key | Range | Meaning |
|---|---|---|
| `tag` | 0 … 255 | tag of this exchange |
| `well` | 0 … 255 | field well of the ASK |
| `amount` | 1 … 65535 | field amount of the ASK, in nanolitres |
| `least` | 1 … `amount` | smallest acceptable amount |
| `most` | 0 … 65534 | longest acceptable wait, in milliseconds |

`least` and `most` are never sent.

**Return value of `transact`**, given back after the exchange is over: a dict that always has exactly these seven keys:

| `state` | `amount` | `wait` | `given` | `left` | `reason` |
|---|---|---|---|---|---|
| `"done"` | of the OFFER | of the OFFER | of the RECEIPT | of the RECEIPT | None |
| `"unsure"` | of the OFFER | of the OFFER | None | None | None |
| `"declined"` | of the OFFER | of the OFFER | None | None | None |
| `"refused"` | None | None | None | None | of the REFUSE |
| `"silent"` | None | None | None | None | None |
| `"garbled"` | None | None | None | None | None |

The seventh key is `second`: 1 if the second chance was used (a repeated ASK or an AGAIN was sent), otherwise 0. `state` is a str, all other values are int or None. Nothing from a damaged frame is ever returned.

## 7. A complete exchange

`{"tag": 0x4C, "well": 5, "amount": 1500, "least": 1400, "most": 800}`, with nominal times. Tick 0 is the first rise of the ASK.

| Tick | Event |
|---|---|
| −60 | the device drives DQ with b7 of 0x35, which is 0 |
| 0 … 4140 | ASK `35 4C 05 DC 05 82 CE`: 70 edges, 60 ticks apart (amount 1500 = 0x05DC, check 0xCE82) |
| 4180 | the device lets go of DQ |
| 5040 | the peer raises DQ |
| 5240 … 11180 | OFFER `B4 4C AA 05 40 01 E5 BE BA 99`: 100 edges (amount 1450 = 0x05AA, wait 320 = 0x0140, token 0xBEE5, check 0x99BA) |
| 11200 | the peer lets go of DQ |
| | 1450 ≥ 1400 and 320 ≤ 800, so the offer is accepted; key = 0xBEE5 + 0x05AA = 0xC48F |
| 11360 | the device drives DQ with b7 of 0x5A, which is 0 |
| 11420 … 14960 | SEAL `5A 4C 8F C4 B7 41`: 60 edges (check 0x41B7) |
| 15000 | the device lets go of DQ |
| 15860 | the peer raises DQ |
| 16060 … 20800 | RECEIPT `E2 4C A8 05 20 4E D6 20`: 80 edges (given 1448 = 0x05A8, left 20000 = 0x4E20, check 0x20D6) |
| 20820 | the peer lets go of DQ |

The first byte of the ASK, 0x35, is on DQ at its ten edges as 0 1 0 0 1 1 1 0 0 1.

`transact` returns `{"state": "done", "second": 0, "amount": 1450, "wait": 320, "given": 1448, "left": 20000, "reason": None}`.
