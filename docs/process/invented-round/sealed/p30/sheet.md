# DRAWBRIDGE: negotiated draws from a metered cartridge

## 1. Purpose
A dispenser (**the device**, which you build) draws metered units (ink, reagent, credit) from a smart cartridge (**the peer**). The device asks for an amount. The cartridge offers what it can give, and the device takes the offer, leaves it, or asks to hear it again if it arrived damaged. The device can also peek at the level of a slot. The cartridge owns the clock, so it can run as slowly as its small processor needs.

One tick is 1/60 microsecond. All times are in ticks. All numbers written `0x` are hexadecimal.

## 2. Wires

| Name | Kind | Driven by | Idle level | Use |
|---|---|---|---|---|
| ASK | out | device, always | 0 | high for the whole length of an exchange |
| BEAT | in | peer, always | 0 | clock; one beat = one high pulse |
| LINE | bidir1 | both in turn | 1 (rests high while nobody drives it) | data |

From the end of its setup on, the device holds ASK at 0 and does not drive LINE, except as described below. While it sends, it drives LINE actively both high and low.

## 3. Messages
A message is a list of **rows** of 4 data bits. Every row is sent as 5 bits: its 4 data bits, most significant first, then one **stair bit**. After the last data row comes one **closing row**, made of 4 **diagonal bits** and its own stair bit. One bit is sent per beat, without gaps between rows. A message with n data rows takes 5·(n+1) beats.

Values of 12 bits take three rows, most significant nibble first.

| Message | Direction | Data rows, in order | Beats |
|---|---|---|---|
| DRAW request | device to peer | `0xD`, slot, tag, amount (3 rows) | 35 |
| PEEK request | device to peer | `0x3`, slot, tag | 20 |
| Answer (all kinds) | peer to device | kind, tag, value (3 rows), note | 35 |
| Verdict | device to peer | code, tag, echo | 20 |

Answer kinds: 
- **OFFER** `0x6`: value = units offered, note = lot number.
- **LEVEL** `0x9`: value = units left in the slot, note = temperature class.
- **REFUSE** `0xC`: value = units left in the slot, note = reason.

Value is 0 to 4095 and note is 0 to 15 in all of them.

Verdict codes: 
- **TAKE** `0xA` and **LEAVE** `0x5`: echo = XOR of the three nibbles of the offered value.
- **AGAIN** `0xE`: echo = 1.
- **DROP** `0x1`: echo = 2.

The tag in a verdict is always the tag of the device's own request.

## 4. Check rule
Number the data rows i = 0 to n-1 and the bits of a row c = 0 to 3 in the order sent (c = 0 is the most significant). Call them b[i][c].

- **Diagonal bits**, sent in the order j = 0, 1, 2, 3: D[j] = XOR over all data rows i of b[i][(i + j) mod 4].
- **Stair bits**: S[i] = S[i-1] XOR the four other bits of row i. The closing row is row n and follows the same rule with its diagonal bits. The start value S[-1] is **0 for messages from the device** and **1 for answers from the peer**. It is not sent.

An answer is **intact** if all 7 stair bits and all 4 diagonal bits agree with this rule. Otherwise it is **damaged**, and none of its contents may be used.

**Example.** DRAW, slot 5, tag 0xB, amount 300 = 0x12C. The rows are D, 5, B, 1, 2, C.

| Row | Data bits | Stair |
|---|---|---|
| 0 | 1101 | 0 xor 1 = 1 |
| 1 | 0101 | 1 xor 0 = 1 |
| 2 | 1011 | 1 xor 1 = 0 |
| 3 | 0001 | 0 xor 1 = 1 |
| 4 | 0010 | 1 xor 1 = 0 |
| 5 | 1100 | 0 xor 0 = 0 |
| closing | 1010 | 0 xor 0 = 0 |

D[0] = b[0][0], b[1][1], b[2][2], b[3][3], b[4][0], b[5][1] = 1^1^1^1^0^1 = 1. 
D[1] = 1^0^1^0^0^0 = 0. D[2] = 0^1^1^0^1^0 = 1. D[3] = 1^0^0^0^0^1 = 0. 
On the wire: `11011 01011 10110 00011 00100 11000 10100`.

## 5. Times

| | Measured from, to | Min | Nominal | Max |
|---|---|---|---|---|
| **Kept by the device** | | | | |
| T1 | ASK rises, to device drives LINE low (claim of the request) | 20 | 40 | 60 |
| T2 | BEAT rises, to LINE carries the device's bit for this beat | 0 | 16 | 36 |
| T3 | last BEAT fall of a device message, to device stops driving LINE | 10 | 30 | 60 |
| T4 | last BEAT fall of an answer that is not stray, to the device's reaction (claim, or ASK falls) | 120 | 240 | 480 |
| T5 | last BEAT fall of a TAKE, LEAVE or DROP verdict, to ASK falls | 100 | 240 | 480 |
| T6 | silence, to ASK falls (section 7) | 2800 | 3000 | 3400 |
| **Kept by the peer** | | | | |
| P1 | device's claim (LINE falls), to first BEAT rise | 120 | 200 | 400 |
| P2 | BEAT high time | 50 | 60 | 80 |
| P3 | BEAT low time inside a message | 50 | 60 | 80 |
| P4 | BEAT rises, to LINE carries the peer's bit for this beat | 0 | 10 | 20 |
| P5 | last BEAT fall of a request or AGAIN verdict, to first BEAT rise of the answer | 200 | 600 | 2000 |
| P6 | last BEAT fall of an answer, to peer stops driving LINE | 10 | 30 | 60 |
| P7 | last BEAT fall of a stray answer, to first BEAT rise of the next answer | 600 | 1000 | 2000 |

**Bits.** In both directions the sender changes LINE only after a BEAT rise, within T2 or P4, and holds the bit until the next BEAT rise (the last bit: until it stops driving). The receiver takes the bit at the BEAT **fall**.

**Claim.** Before each of its messages the device drives LINE low and holds it low until the first BEAT rise. This claim is not a bit. The peer answers it with the beats of the message.

**Handover.** After its last bit the sender stops driving LINE. The peer starts driving LINE only with the first bit of its answer, after the first BEAT rise. It makes no claim.

## 6. The exchange
1. The device raises ASK, claims LINE after T1 and sends the request. It then stops driving LINE (T3).
2. The peer sends an answer.
3. The device reacts, within T4 unless the answer is stray. Take the first line that fits:

| Answer | Reaction | status |
|---|---|---|
| damaged, the first damaged one in this exchange | claim, send AGAIN. ASK stays high and the exchange goes on at step 2 with a repeated answer | |
| damaged, the second damaged one in this exchange | claim, send DROP, end | `"damaged"` |
| **stray**: the tag differs from the request's tag, whatever the kind, REFUSE included | none: ASK stays high, the device does not drive LINE, and the exchange goes on at step 2 with the next answer (P7) | |
| **stray**: the kind does not fit, which is LEVEL to a DRAW, OFFER to a PEEK, or a kind not listed in section 3 | none, as in the line above | |
| REFUSE (to DRAW or PEEK) | no verdict: ASK falls | `"refused"` |
| LEVEL (to PEEK) | no verdict: ASK falls | `"level"` |
| OFFER with least ≤ value ≤ amount | claim, send TAKE, end | `"taken"` |
| OFFER with any other value | claim, send LEAVE, end | `"left"` |

A stray answer was meant for somebody else. Any number of them may come in one exchange, before or after a damaged answer. They do not count as damaged. The answer that follows an AGAIN may be stray too, so the whole table applies to every answer, the repeated one included.

"No verdict" means that the device does not drive LINE at all. "End" means that the device stops driving LINE (T3) and then lets ASK fall (T5). ASK is high without a break from the start of the exchange to its end.

## 7. Silence
The peer may fall silent at any point:

- after a claim of the device, before the first beat of the request or verdict;
- in the middle of a request or verdict;
- when an answer is due, also after an AGAIN or after a stray answer;
- in the middle of an answer. It then stops driving LINE within P6 of its last BEAT fall.

It always leaves BEAT low. Whenever the device waits for a BEAT edge, T6 counts from the later of its last claim and the last BEAT edge. If no BEAT edge comes, ASK falls after T6. If the device is driving LINE, it holds the level it has and stops driving LINE together with the fall of ASK or up to 60 ticks earlier. It sends nothing more in this exchange. The status is `"silent"`, whatever verdict was being sent, and value and note are None.

## 8. The user's side
`transact` gets a dict with exactly these keys:

| Key | Value |
|---|---|
| `"kind"` | `"draw"` or `"peek"` |
| `"slot"` | 0 to 15 |
| `"tag"` | 0 to 15 |
| `"amount"` | 1 to 4095 for a draw, 0 for a peek |
| `"least"` | 1 to amount for a draw, 0 for a peek: the smallest offer worth taking |

The device starts an exchange once `transact` is called for it, one exchange per call. `transact` returns after ASK has fallen.

Two limits apply to the pauses between exchanges, and both must be kept:
- **Each pause:** the peer gives up if ASK has not risen 120,000 ticks after the call.
- **Whole run:** a run is 12 exchanges. It must be over, pauses included, 1,190,000 ticks after the end of the device's setup. The exchanges themselves take less than 310,000 ticks of this, so the pauses may take 73,000 ticks each on average.

Within these limits any pause is allowed.

`transact` returns a dict with exactly these keys:

| Key | Value |
|---|---|
| `"status"` | the str from section 6 or 7 |
| `"value"` | int, the value of the intact answer, for `"taken"`, `"left"`, `"level"` and `"refused"`; otherwise None |
| `"note"` | int, the note of the intact answer, for the same four; otherwise None |
| `"damaged"` | int, number of damaged answers received in this exchange: 0, 1 or 2 |
| `"strays"` | int, number of stray answers received in this exchange, 0 or more |

`"damaged"` and `"strays"` are counted for every status, `"silent"` included. An answer cut off by silence counts as neither.

## 9. A complete exchange (nominal times)
Call: `{"kind": "draw", "slot": 5, "tag": 11, "amount": 300, "least": 250}`

| Time | Event |
|---|---|
| 0 | ASK rises |
| 40 | device drives LINE low (claim) |
| 240 | first BEAT rise. 35 beats of 120 ticks carry `11011 01011 10110 00011 00100 11000 10100` |
| 4380 | last BEAT fall of the request |
| 4410 | device stops driving LINE |
| 4980 | first BEAT rise of the answer: OFFER, tag 0xB, value 280 = 0x118, note 4: `01101 10110 00011 00010 10001 01000 11011` |
| 9120 | last BEAT fall of the answer |
| 9150 | peer stops driving LINE |
| 9360 | device drives LINE low (claim), as the answer is intact and 250 ≤ 280 ≤ 300 |
| 9560 | first BEAT rise of the verdict: TAKE, tag 0xB, echo 1^1^8 = 8: `10100 10111 10000 11110` |
| 11900 | last BEAT fall of the verdict |
| 11930 | device stops driving LINE |
| 12140 | ASK falls |

Return: `{"status": "taken", "value": 280, "note": 4, "damaged": 0, "strays": 0}`
