# TURNSTILE: link between a dispenser and its liquid pods

## 1. Purpose
A dispenser (the **host**) holds exchangeable pods, each with a small pump and a tank. Over TURNSTILE the host reads a pod's tank, asks it for doses, and can put all pods on hold at once. Pods may be slow and irregular, so there is no clock rate: the host requests every single step and the pod acknowledges it. Your device is the **pod**. The host starts every exchange.

One tick is 1/60 µs. All times are in ticks. Exchanges are counted from 0.

## 2. Wires
| Name | Kind | Driven by | Idle | Use |
|---|---|---|---|---|
| STEP | in | host | 0 | high: a step is requested |
| TOOK | out | pod | 0 | high: the step is acknowledged |
| DA | od | both, pull low only | 1 (pull-up) | symbol, first wire |
| DB | od | both, pull low only | 1 (pull-up) | symbol, second wire |
| RDY | out | pod | 0 | high: the pod is ready for the next exchange |

From the end of its setup the pod keeps TOOK and RDY at 0 and does not pull DA or DB, except where this sheet says otherwise.

## 3. Symbols and bits
DA and DB together show one of four symbols:

| Symbol | DA | DB |
|---|---|---|
| A | 0 | 1 |
| B | 1 | 0 |
| C | 0 | 0 |
| open | 1 | 1 |

A, B and C form a ring: A → B → C → A. A bit is the **turn** from the previous symbol to the new one:
- bit **1** is one place forward (A→B, B→C, C→A);
- bit **0** is one place back (A→C, C→B, B→A).

A correct message never shows the same symbol in two steps running. Every message, request or reply, starts from symbol C (its opening) and ends with one step that shows "open" (the **stop step**). One step carries one bit. The stop step carries none.

## 4. Course of an exchange
1. **Ready.** After `transact` was called and all values are loaded, the pod raises RDY. It must not raise RDY before the call, nor before the previous exchange is over.
2. **Opening of the request.** The host pulls DA and DB low together (symbol C) while STEP is low. RDY goes low after this edge (T1) and stays low until the next exchange is prepared. After the last exchange it stays low.
3. **Request steps**, one per bit, then the stop step. In each: the host sets the symbol; it raises STEP; the pod raises TOOK; the host drops STEP; the pod drops TOOK. The symbol is steady from T3 before STEP rises until STEP falls. The pod acknowledges **every** step in this way, also in a damaged or foreign request, and also the stop step. It does not pull DA or DB during a request.
4. **Decision.** The last edge of the request is the falling edge of STEP in the stop step. If the pod must reply, it opens the reply by pulling DA and DB both low (symbol C) within T8. If it must stay silent, it does not pull DA or DB at all, and the exchange is over when TOOK has fallen. The falling edge of TOOK (T6) and the opening of the reply (T8) are independent; either may come first.
5. **Reply steps.** The pod holds symbol C until STEP rises for the first reply step. In each step: the host raises STEP; the pod sets the symbol, then raises TOOK; the host reads the symbol and drops STEP; the pod drops TOOK. The symbol must be steady from T7 before TOOK rises until STEP falls. While STEP is low between two steps, and from the rise of STEP until T7 before TOOK rises, DA and DB may show anything.
6. **End.** After the last check bit the host requests one more step. The pod shows "open" in it, by letting go of both wires, and does not pull them again. The exchange is over when TOOK has fallen in this step. The host always requests steps until it has seen "open".

TOOK has no edges other than those described here: one rise for each rise of STEP, one fall for each fall of STEP.

## 5. Times
| | From | To | Min | Nominal | Max | Kept by |
|---|---|---|---|---|---|---|
| T0 | RDY rises | host opens the request | 100 | 200 | no limit | host |
| T1 | request opened (DA, DB fall) | RDY falls | 0 | 100 | 400 | pod |
| T2 | request opened | first symbol of the request set | 60 | 90 | 140 | host |
| T3 | request symbol set | STEP rises | 20 | 30 | 60 | host |
| T4 | STEP rises | TOOK rises (request and reply) | 0 | 40 | 120 | pod |
| T5 | TOOK rises | STEP falls | 20 | 30 | 60 | host |
| T6 | STEP falls | TOOK falls (request and reply) | 0 | 40 | 120 | pod |
| T7 | last change of DA or DB for this step | TOOK rises (reply) | 12 | 24 | within T4 | pod |
| T8 | STEP falls in the stop step of the request | reply opened: first wire low not before min, both low not after max | 30 | 80 | 140 | pod |
| T9 | TOOK falls | next request symbol set | 10 | 20 | 40 | host |
| T10 | both have happened: reply opened and TOOK low | STEP rises for the first reply step | 40 | 60 | 100 | host |
| T11 | TOOK falls | STEP rises for the next reply step | 30 | 50 | 100 | host |

## 6. Messages
Fields are sent in the order given. Every field is sent **least significant bit first**, except the check value, which is sent **most significant bit first** (bit 11 first).

**Requests:** `pod` (4 bits), `verb` (4 bits), body, `check` (12 bits).

| Verb | Code | Body | Sent to | Bits in all, without stop step |
|---|---|---|---|---|
| GAUGE | 0x3 | none | one pod | 20 |
| DOSE | 0x5 | `volume` (16), `speed` (8) | one pod | 44 |
| HOLD | 0xA | `reason` (8) | everyone | 28 |
| FREE | 0xC | none | everyone | 20 |

Pods have the numbers 0 to 14. Pod number 15 means everyone. The host sends no other codes, always sends GAUGE and DOSE to one pod, and always sends HOLD and FREE to everyone. No request, damaged or not, has more than 45 steps including its stop step.

**Replies:** `kind` (4 bits), body, `check` (12 bits).

| Kind | Code | Body | Bits in all, without stop step |
|---|---|---|---|
| LEVEL | 0x6 | `stock` (16), `temp` (8, two's complement) | 40 |
| GRANT | 0x9 | `left` (16) | 32 |
| DENY | 0xE | `cause` (4) | 20 |

## 7. Check value
The check value is a 12-bit register R. For each bit b of the message before the check field, in the order of sending:
1. x = (bit 11 of R) XOR b
2. R = (R shifted left by one) AND 0xFFF
3. if x is 1, R = R XOR **0x4B7** (polynomial x¹² + x¹⁰ + x⁷ + x⁵ + x⁴ + x² + x + 1)

The final R is the check value. It is not inverted. The start value of R is
- **0x9D2** for a request;
- for a reply, **the check value of the request that is being answered**.

**Example.** GAUGE to pod 6: the bits are 0 1 1 0 (pod 6), 1 1 0 0 (verb 0x3). R starts at 0x9D2 and becomes 0x713, 0xA91, 0x522, 0xA44, 0x488, 0xDA7, 0xFF9, **0xB45**. The check bits are sent as 1 0 1 1 0 1 0 0 0 1 0 1.

## 8. What the pod does
The pod keeps one flag, **held**. It is clear after setup, lasts from one exchange to the next, and is changed only by a good HOLD or FREE.

Go through this list from the top. The first case that fits applies.

1. **Damaged:** a step repeats the symbol before it (the opening C counts as the symbol before the first step), or the number of bits is not the right one for the verb, or the check value is wrong. The pod stays silent and changes nothing.
2. **Foreign:** the pod number is neither the pod's own nor 15. The pod stays silent and changes nothing.
3. **HOLD:** set held. Stay silent.
4. **FREE:** clear held. Stay silent.
5. **GAUGE:** reply LEVEL with `stock` and `temp` from the exchange dict. This is also done while held.
6. **DOSE:** the first of these that fits:
   - held is set: reply DENY with cause 1;
   - `speed` is greater than `top_speed`: reply DENY with cause 2;
   - `volume` is greater than `stock`: reply DENY with cause 3;
   - otherwise: reply GRANT with `left` = `stock` − `volume`.

After a silent exchange the pod handles the next request as usual. The pod does not carry `stock` over: each exchange uses the value in its own dict.

## 9. Interface to the user
`transact` gets one dict per exchange with exactly these keys, all plain int:

| Key | Range | Meaning |
|---|---|---|
| `pod` | 0 to 14 | the pod's own number |
| `stock` | 0 to 65535 | liquid in the tank |
| `temp` | −128 to 127 | temperature |
| `top_speed` | 0 to 255 | fastest speed allowed |

The dict does not say what the host will send. `transact` returns after the exchange is over. It returns a dict with exactly the keys shown; `event` is a str, all others are plain int (unsigned) as received:

| Case | Return value |
|---|---|
| damaged | `{"event": "damaged"}` |
| foreign | `{"event": "foreign"}` |
| HOLD | `{"event": "hold", "reason": reason}` |
| FREE | `{"event": "free"}` |
| GAUGE | `{"event": "gauge"}` |
| DOSE, granted | `{"event": "grant", "volume": volume, "speed": speed}` |
| DOSE, denied | `{"event": "deny", "cause": cause, "volume": volume, "speed": speed}` |

A pause of any length between exchanges is allowed: the host waits for RDY as long as needed. Only a whole session of 12 exchanges, pauses included, must be over within 1,000,000 ticks.

## 10. One complete exchange
The dict is `{"pod": 6, "stock": 5000, "temp": -7, "top_speed": 90}`. The host sends GAUGE to pod 6.

1. RDY rises. Later the host pulls DA and DB low (C). RDY falls.
2. Request, 20 bits and the stop step:

   | Field | Bits as sent | Symbols |
   |---|---|---|
   | pod = 6 | 0110 | B C A C |
   | verb = 0x3 | 1100 | A B A C |
   | check = 0xB45 | 1011 0100 0101 | A C A B, A B A C, B C B C |
   | stop | | open |

3. STEP falls in the stop step. TOOK falls, and 30 to 140 ticks after that fall of STEP the pod has pulled DA and DB low (C).
4. Reply LEVEL, 40 bits and the stop step. 5000 is 0x1388, −7 is 0xF9. The check register starts at 0xB45 and ends at 0x0A2:

   | Field | Bits as sent | Symbols |
   |---|---|---|
   | kind = 0x6 | 0110 | B C A C |
   | stock = 0x1388 | 0001 0001 1100 1000 | B A C A, C B A B, C A C B, C B A C |
   | temp = 0xF9 | 1001 1111 | A C B C, A B C A |
   | check = 0x0A2 | 0000 1010 0010 | C B A C, A C A C, B A B A |
   | stop | | open |

5. TOOK falls in the stop step. `transact` returns `{"event": "gauge"}`.
