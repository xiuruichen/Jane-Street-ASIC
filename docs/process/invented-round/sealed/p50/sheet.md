# OSTLER: power lease link

**Purpose.** A *load* (the device you build) leases electrical power from a *supply shelf* (the peer) that feeds eight ports. The load bids for watts, the shelf offers what it can spare, and the load takes or leaves the offer at once, so that the shelf never holds power back for nobody. A lease is given back in the same way. Every exchange is started by the load, which also makes the clock.

All times are in ticks (60 ticks = 1 microsecond), measured between edges on the wires.

## 1. Wires

| Name | Kind | Driven by | Idle level |
|---|---|---|---|
| BEAT | out | device only, always | low |
| LEFT | od (pull-up) | both; only pulled low or released | high (released) |
| RIGHT | od (pull-up) | both; only pulled low or released | high (released) |

LEFT and RIGHT are the *lanes*. From the end of its setup the device holds BEAT low and both lanes released whenever these rules do not say otherwise.

## 2. Symbols, digits, fence

One *beat* is one high pulse of BEAT and carries one symbol, valid at the rise of BEAT:

| Symbol | LEFT | RIGHT |
|---|---|---|
| 0 | low | high |
| 1 | high | low |
| 2 | low | low |
| none (illegal) | high | high |

Two beats form a *pair* (a, b), a first. Its value is 3a + b:

- value 0, the pair (0, 0), is the **fence**
- values 1 to 8 are the octal **digit** value − 1

| Digit | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
|---|---|---|---|---|---|---|---|---|
| Pair | 0,1 | 0,2 | 1,0 | 1,1 | 1,2 | 2,0 | 2,1 | 2,2 |

Numbers of several digits are sent with the most significant octal digit first.

## 3. Frames

Bids (load to shelf) and answers (shelf to load) have the same layout: 10 pairs, 20 beats.

| Pair | 1 | 2 | 3 | 4, 5, 6 | 7, 8 | 9, 10 |
|---|---|---|---|---|---|---|
| Content | fence | kind | port | amount (0..511) | ticket (0..63) | check (0..63) |

| Kind | Name | Sent by | Amount | Ticket |
|---|---|---|---|---|
| 1 | LEASE | load | watts wanted | 0 |
| 2 | RETURN | load | watts given back | ticket of the lease |
| 4 | OFFER | shelf | watts offered | ticket of the new lease |
| 5 | RECEIPT | shelf | watt-hours used | ticket of the lease |
| 6 | SHUT | shelf | seconds until the shelf serves again | 0 |

A good answer to a LEASE is an OFFER or a SHUT. A good answer to a RETURN is a RECEIPT or a SHUT. No other undamaged kinds occur.

**Check.** Let d1..d7 be the seven digits of pairs 2 to 8 in the order sent.
S = start + 1·d1 + 3·d2 + 5·d3 + 7·d4 + 9·d5 + 11·d6 + 13·d7, where start is **21 in a bid** and **42 in an answer**. The check is 63 − (S mod 64), sent as two octal digits.

*Example:* LEASE, port 3, 300 watts (octal 454), ticket 0. The digits are 1 3 4 5 4 0 0. S = 21 + 1 + 9 + 20 + 35 + 36 + 0 + 0 = 122; 122 mod 64 = 58; check = 5, sent as digits 0 5.

**Verdict** (load to shelf): 2 pairs, 4 beats, no fence: the digit v, then the digit 7 − v.

| Verdict | v | Digits | Symbols |
|---|---|---|---|
| TAKE | 1 | 1 6 | 0 2 2 1 |
| LEAVE | 2 | 2 5 | 1 0 2 0 |
| AGAIN | 4 | 4 3 | 1 2 1 1 |

## 4. Course of an exchange

**Step 1, bid.** The load sends its bid (LEASE or RETURN), then leaves BEAT low and releases the lanes. The shelf reacts in one of three ways:

- **Nod:** it pulls LEFT low, with RIGHT high. This is already the first symbol of its answer. Go to step 2.
- **Refusal:** it pulls RIGHT low, with LEFT high, and releases it after a while. BEAT stays low during a refusal.
- **Silence:** neither lane goes low.

After a refusal or silence the load sends the same bid again, unchanged. It sends **at most 3 bids** in one exchange; refusals and silences count together. If the third bid is also refused or met with silence, the exchange is over.

**Step 2, answer.** The load makes 20 beats and reads one symbol at each. The shelf changes the lanes after each fall of BEAT and releases them after the last one. The load does not pull a lane from the nod until its verdict.

An answer is **damaged** if at least one of these holds:

- a beat has no symbol (both lanes high)
- pair 1 is not the fence
- a pair from 2 to 10 is a fence
- the check is wrong
- the port differs from the port of the bid

**Step 3, reaction of the load.**

| Answer | Reaction |
|---|---|
| damaged, the 1st or 2nd answer of this exchange | verdict AGAIN |
| damaged, the 3rd answer of this exchange | verdict LEAVE; the exchange is over |
| good OFFER, amount ≥ `floor` | verdict TAKE; the exchange is over |
| good OFFER, amount < `floor` | verdict LEAVE; the exchange is over |
| good RECEIPT or good SHUT | **no verdict**, nothing at all on the wires; the exchange is over |

This applies to LEASE and RETURN alike. After AGAIN the shelf always nods and sends its answer again, without a new bid: go to step 2. There is no refusal or silence after AGAIN.

**End.** The exchange is over

- after a TAKE or LEAVE: at the last fall of BEAT in the verdict
- after a good RECEIPT or SHUT: at the last fall of BEAT in the answer
- after a third refusal: when RIGHT is high again
- after a third silence: 800 ticks after the last fall of BEAT in the bid

`transact` returns only after the exchange is over, whatever the status: never while a verdict still has to be sent or is being sent, and never before the last fall of BEAT in a good RECEIPT or SHUT. Nothing further happens on the wires until the next exchange.

## 5. Times

Kept by the device:

| | Time | Min | Nom | Max |
|---|---|---|---|---|
| T1 | BEAT high, every beat | 30 | 40 | 60 |
| T2 | BEAT low, between two beats of the same frame or verdict | 30 | 40 | 60 |
| T3 | Lanes stable before the rise of BEAT, symbols of the device | 10 | 40 | – |
| T4 | Lanes stable after the rise of BEAT, symbols of the device | 20 | 40 | – |
| T5 | Device first pulls a lane low, to the first rise of BEAT, for a bid or verdict | 10 | 40 | 100 |
| T6 | Last fall of BEAT in a bid or verdict, to both lanes released by the device (it may release them earlier, once T4 is kept) | – | 0 | 30 |
| T7 | LEFT falls (nod), to the first rise of BEAT for the answer | 60 | 150 | 300 |
| T8 | **Last fall of BEAT in the answer, to the first rise of BEAT in the verdict** | 60 | 105 | 150 |
| T9 | Last fall of BEAT in the answer, to the device pulling a lane low for the verdict | 24 | 65 | – |
| T10 | End of a refusal (RIGHT rises), to the first rise of BEAT in the repeated bid | 200 | 350 | 500 |
| T11 | Silence: last fall of BEAT in the bid, to the first rise of BEAT in the repeated bid | 800 | 950 | 1100 |
| T12 | End of an exchange, to the first rise of BEAT in the next one | 200 | – | – |
| T13 | Call of `transact`, to the first rise of BEAT; after that the shelf gives up | – | – | 100,000 |

A run is ten exchanges. The whole run, with all pauses, must be finished within 1,200,000 ticks. Ten waits of the full T13 and ten exchanges at their slowest permitted times fit into this, with about 80,000 ticks left for all the time between the end of an exchange and the next call of `transact`.

Kept by the shelf:

| | Time | Min | Nom | Max |
|---|---|---|---|---|
| P1 | Last fall of BEAT in a bid, to the nod or the start of a refusal; also last fall of BEAT in an AGAIN, to the nod | 60 | 250 | 600 |
| P2 | Length of a refusal (RIGHT low) | 80 | 120 | 160 |
| P3 | Fall of BEAT in the answer, to the next symbol on the lanes, or to their release after the last beat | 4 | 10 | 20 |

If no lane has gone low 600 ticks after the last fall of the bid, it is a silence. The shelf keeps each symbol of its answer unchanged until the next fall of BEAT.

## 6. What the user hands over and gets back

The exchange dict always has all five keys:

| Key | Value |
|---|---|
| `"op"` | `"lease"` (send LEASE) or `"return"` (send RETURN) |
| `"port"` | int 0..7 |
| `"watts"` | int 1..511, the amount of the bid |
| `"floor"` | int, the smallest offer that is taken: 1..`watts` for a lease; 0 and without meaning for a return |
| `"ticket"` | int 0..63, the ticket of the bid; 0 for a lease |

`transact` returns a dict with exactly these keys:

| Key | Value |
|---|---|
| `"status"` | str, see below |
| `"amount"` | int, the amount of the good answer; `None` if there was none |
| `"ticket"` | int, the ticket of the good answer; `None` if there was none |
| `"bids"` | int 1..3, number of bids sent in this exchange |
| `"agains"` | int 0..2, number of AGAIN verdicts sent in this exchange |

| `status` | Case | `amount`, `ticket` |
|---|---|---|
| `"taken"` | good OFFER, TAKE sent | from the OFFER |
| `"left"` | good OFFER, LEAVE sent | from the OFFER |
| `"returned"` | good RECEIPT | from the RECEIPT |
| `"shut"` | good SHUT | from the SHUT (ticket 0) |
| `"garbled"` | third answer damaged, LEAVE sent (`agains` is 2) | `None`, `None` |
| `"refused"` | three bids failed, the third by a refusal (`bids` is 3, `agains` is 0) | `None`, `None` |
| `"silent"` | three bids failed, the third by silence (`bids` is 3, `agains` is 0) | `None`, `None` |

## 7. A complete exchange

Dict: `{"op": "lease", "port": 3, "watts": 300, "floor": 250, "ticket": 0}`. Times are nominal and count from the first rise of BEAT.

1. At −40 the load pulls LEFT low (symbol 0). From 0 to 1520 BEAT rises every 80 ticks, 20 times. Bid:

   | fence | 1 | 3 | 4 | 5 | 4 | 0 | 0 | 0 | 5 |
   |---|---|---|---|---|---|---|---|---|---|
   | 0 0 | 0 2 | 1 1 | 1 2 | 2 0 | 1 2 | 0 1 | 0 1 | 0 1 | 2 0 |

   The last fall is at 1560; the load releases the lanes.
2. At 1810 the shelf nods: LEFT goes low.
3. From 1960 to 3480 the load makes 20 beats and reads an OFFER for port 3, 280 watts (octal 430), ticket 37 (octal 45). S = 42 + 4 + 9 + 20 + 21 + 0 + 44 + 65 = 205; 205 mod 64 = 13; check = 50 (octal 62).

   | fence | 4 | 3 | 4 | 3 | 0 | 4 | 5 | 6 | 2 |
   |---|---|---|---|---|---|---|---|---|---|
   | 0 0 | 1 2 | 1 1 | 1 2 | 1 1 | 0 1 | 1 2 | 2 0 | 2 1 | 1 0 |

   The last fall is at 3520; the shelf releases the lanes at 3530.
4. The answer is good and 280 ≥ 250, so the load sends TAKE: it pulls LEFT low at 3585, and BEAT rises at 3625, 3705, 3785 and 3865 with the symbols 0 2 2 1. The last fall is at 3905; the load releases the lanes and the exchange is over.
5. `transact` returns `{"status": "taken", "amount": 280, "ticket": 37, "bids": 1, "agains": 0}`.

Had the check been wrong, the load would have sent AGAIN (1 2 1 1) at the same times, and the shelf would have nodded again 60 to 600 ticks after its last fall.
