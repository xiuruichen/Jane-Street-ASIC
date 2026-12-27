# STOWAGE: drawing material from a magazine

## 1. Purpose
A **head** (the device you build) draws material from a **magazine** with 64 bays. The head names a bay and the amount it wants. The magazine says what it has, the head decides on the spot whether to take it, and the magazine confirms with a lot number. The magazine may be slow, busy, or not there at all, so every step is requested and acknowledged and there is no bit rate.

One tick is 1/60 µs. All times are in ticks, measured between edges on the wires. "Edge" means a change in either direction.

## 2. Wires

| Name | Kind | Driven by | Idle | Meaning |
|---|---|---|---|---|
| SEAT | out | head | 0 | 1 during an exchange |
| REQ | out | head | 0 | every edge requests one step |
| ACK | in | magazine | 0 | every edge acknowledges one step |
| L0, L1 | bidir0 | both in turn | not driven, rests at 0 | value of the step, L0 is the low bit |
| M | bidir0 | both in turn | not driven, rests at 0 | 1 on the last step of a field |

L0, L1 and M are "the lanes". The side whose turn it is drives all three; the other side drives none. While SEAT is low the head drives no lane (except for t11). When its setup is over, the head holds SEAT and REQ at 0 and drives no lane.

## 3. Steps
A **step** is one edge of REQ followed by one edge of ACK. Rising and falling edges count alike. Both wires start each exchange at 0, so the first step is a rise of both. The head never moves REQ again before ACK has answered.

- **Head talks:** the head puts a symbol on the lanes, then moves REQ. The magazine reads the lanes, then moves ACK. The head keeps the symbol unchanged from t2 before the REQ edge until the ACK edge.
- **Magazine talks:** the head moves REQ. The magazine puts a symbol on the lanes, then moves ACK. The symbol is valid from t13 before the ACK edge until at least 10 ticks after the next REQ edge; the last symbol of a message is valid until at least 40 ticks after its ACK edge.

## 4. Coding
A message is a row of **fields**, each a whole number, in the order given in section 5. There is no gap or mark between messages other than the change of talker.

1. Write the number in base 4. Send the **lowest digit first**. Use no needless zero digits at the high end; the number 0 is the single digit 0.
2. Each step carries one digit x as a rolled value g = L0 + 2·L1:
   **g = (x + p + 1) mod 4**, where p is the g of the step before in the same message, and p = 0 for the first step of every message. p runs on from field to field. The receiver finds x = (g − p − 1) mod 4.
3. M = 1 on the last digit of **every** field, and 0 on all other digits.

Example: the fields 9, 300 have the digits 1 2 and 0 3 2 0 1. The steps (g, * for M = 1) are 2 1* 2 2 1 2 0*.

**Check rule:** there is no check field. Nothing is added to a message and nothing is verified.

## 5. Messages

| Message | Talker | Fields |
|---|---|---|
| CALL | head | bay (0–63), want (1–4095) |
| REPLY | magazine | kind (one digit), then by kind: |
| | | 0 BARE: reason (0–3) |
| | | 1 STOCK: amount (0–4095), grade (0–3; 0 is best) |
| | | 2 BUSY: nothing more |
| | | 3 SHUT: nothing more |
| DECISION | head | kind (one digit), then by kind: |
| | | 0 LEAVE: nothing more |
| | | 1 TAKE: amount taken (1–4095) |
| | | 2 AGAIN: nothing more |
| RECEIPT | magazine | lot (0–65535) |

The magazine sends only messages that obey this table and section 4.

## 6. The exchange
1. The head raises SEAT and sends CALL.
2. The head lets go of the lanes and reads the REPLY.
3. The head acts on the REPLY:
   - **BARE** or **SHUT**: these must not be answered. No further step; go to 5.
   - **BUSY**: if fewer than `patience` AGAINs were sent in this exchange, send AGAIN and go back to 2 to read a new REPLY. Otherwise send LEAVE and go to 5. With `patience` 0 the first BUSY is therefore answered with LEAVE.
   - **STOCK**: if amount ≥ `least` **and** grade ≤ `worst`, send TAKE with the smaller of `want` and amount, and go to 4. Otherwise send LEAVE and go to 5.
4. The head lets go of the lanes and reads the RECEIPT. Go to 5.
5. **Close:** the head lowers SEAT. If REQ is high it then returns it to 0; this edge is not a step. If REQ is low it stays low. The magazine returns ACK to 0 in the same way; that edge is not a step either.

**No answer.** The magazine may stop answering at any step of any message. It then moves ACK no more in this exchange. If no ACK edge follows a REQ edge, the head gives up in the window t9 by lowering SEAT, and closes as in 5. It does not repeat the step or the exchange. The next exchange runs as usual.

## 7. Times

Kept by the head ("–" means no limit):

| | From | To | min | nominal | max |
|---|---|---|---|---|---|
| t1 | rise of SEAT | first REQ edge | 40 | 100 | 400 |
| t2 | all lanes driven and steady | REQ edge of a step in which the head talks | 16 | 24 | – |
| t3 | ACK edge | next REQ edge, same message | 30 | 60 | 600 |
| t4 | last ACK edge of the head's message | head has let go of all lanes | 0 | 30 | 60 |
| t5 | last ACK edge of the head's message | first REQ edge of the magazine's message | 90 | 120 | 600 |
| t6 | last ACK edge of a REPLY | head begins to drive lanes for DECISION | 70 | 98 | – |
| t7 | last ACK edge of a REPLY | first REQ edge of DECISION (**deadline**) | 100 | 122 | 144 |
| t8 | last ACK edge of the exchange (none missing) | fall of SEAT | 90 | 145 | 200 |
| t9 | REQ edge that got no ACK edge | fall of SEAT | 900 | 1000 | 1100 |
| t10 | fall of SEAT | fall of REQ, if it was high | 20 | 60 | 100 |
| t11 | fall of SEAT | head has let go of all lanes | – | 30 | 60 |
| t12 | fall of SEAT | next rise of SEAT | 400 | 500 | – |

t4 also applies after LEAVE. t11 matters only if the head was talking when it gave up; it then holds the unanswered symbol unchanged for at least 880 ticks after the REQ edge. The head may drive the lanes for CALL from the rise of SEAT on.

Kept by the magazine:

| | From | To | min | nominal | max |
|---|---|---|---|---|---|
| | REQ edge, head talks | ACK edge | 20 | 60 | 300 |
| | REQ edge, magazine talks | symbol on the lanes | 10 | 20 | 30 |
| t13 | symbol on the lanes | ACK edge | 20 | 40 | 250 |
| | last ACK edge of the magazine's message | magazine has let go of the lanes | 40 | 50 | 60 |
| | fall of SEAT | ACK back to 0, if it was high | 20 | 100 | 200 |
| | fall of SEAT | magazine has let go of the lanes, if it stopped answering within its own message | 10 | 50 | 100 |

SEAT rises only after `transact` was called for the exchange, and at most 100,000 ticks after that; then the magazine gives up waiting. Each call makes exactly one exchange, and outside exchanges SEAT and REQ do not move. A run of 12 exchanges, pauses included, must be over within 1,200,000 ticks.

## 8. What the user hands over and gets back
The exchange dict has exactly these keys, all int:

| Key | Range | Meaning |
|---|---|---|
| `bay` | 0–63 | sent in CALL |
| `want` | 1–4095 | sent in CALL, most that is taken |
| `least` | 1–`want` | smallest amount worth taking |
| `worst` | 0–2 | worst grade accepted (grade 3 is never accepted) |
| `patience` | 0–3 | largest number of AGAINs |

`transact` returns, after the close, a dict with **always all** of these keys: `end` (str), `amount`, `grade`, `lot`, `reason` (int or None), `again`, `steps` (int).

| `end` | When | `amount` | `grade` | `lot` | `reason` |
|---|---|---|---|---|---|
| `"taken"` | RECEIPT complete | amount taken | as received | as received | None |
| `"left"` | STOCK answered with LEAVE | amount offered | as received | None | None |
| `"busy"` | BUSY answered with LEAVE | None | None | None | None |
| `"bare"` | BARE | None | None | None | as received |
| `"shut"` | SHUT | None | None | None | None |
| `"lost"` | no answer at a step of RECEIPT | amount taken | as received | None | None |
| `"silent"` | no answer at any other step: of CALL, of any REPLY, or of any DECISION (LEAVE, TAKE or AGAIN) | None | None | None | None |

So a TAKE of which any step was not acknowledged gives `"silent"`, not `"lost"`, and a LEAVE that was not acknowledged gives `"silent"`, not `"left"` or `"busy"`.

`again` is the number of AGAINs that were acknowledged; an AGAIN without an ACK edge does not count, and those acknowledged before the magazine fell silent do. `steps` is the number of all acknowledged steps of the exchange, in both directions; a step without an ACK edge does not count, nor do the edges of the close. Both are given in every case.

## 9. One complete exchange
Handed over: `{"bay": 9, "want": 300, "least": 100, "worst": 1, "patience": 1}`

| Steps | Message | Fields | g (* means M = 1) |
|---|---|---|---|
| 1–7 | CALL | 9, 300 | 2 1* 2 2 1 2 0* |
| 8 | REPLY | 2 (BUSY) | 3* |
| 9 | DECISION | 2 (AGAIN; 0 of 1 used so far) | 3* |
| 10–15 | REPLY | 1 (STOCK), 150, 1 | 2* 1 3 1 0* 2* |
| 16–20 | DECISION | 1 (TAKE), 150 | 2* 1 3 1 0* |
| 21–24 | RECEIPT | 77 | 2 2 3 1* |

150 ≥ 100 and 1 ≤ 1, so the head takes min(300, 150) = 150. The digits of 150 are 2 1 1 2, those of 77 are 1 3 0 1.

With nominal times: SEAT rises at 0. The lanes carry g = 2, M = 0 from 76, REQ rises at 100, ACK rises at 160, REQ falls at 220 for step 2, and so on. Suppose the ACK edge of step 8 is at tick T: the magazine lets go at T + 50, the head drives g = 3, M = 1 from T + 98 and moves REQ at T + 122. If the ACK edge of step 9 is at U, the head lets go at U + 30 and moves REQ for step 10 at U + 120. After the ACK edge of step 24 at V, SEAT falls at V + 145. REQ and ACK have made 24 edges each and are low already, so they stay.

Returned: `{"end": "taken", "amount": 150, "grade": 1, "lot": 77, "reason": None, "again": 1, "steps": 24}`

Had the magazine not answered step 12, SEAT would have fallen 1000 ticks after the REQ edge of step 12. Eleven steps were acknowledged and REQ, after 12 edges, is low. Returned: `{"end": "silent", "amount": None, "grade": None, "lot": None, "reason": None, "again": 1, "steps": 11}`
