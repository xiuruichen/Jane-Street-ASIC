# SLUICE: a link between an irrigation host and a four-gate valve head

## 1. Purpose
A **host** controls a **head** that has four water gates, numbered 0 to 3. Each gate has an *opening* from 0 (shut) to 100 (fully open). The host can look at a gate, nudge it, set several gates at once, or shut everything. The device to be built is the **head**. The host starts every exchange, but the head supplies the clock in both directions, so it sets the pace.

One tick is 1/60 microsecond. All times are in ticks and are measured between edges on the wires. Every time that the head must keep is a hard limit from minimum to maximum.

## 2. Wires

| name | kind | driven by | idle | meaning |
|---|---|---|---|---|
| `RDY` | out | head | 0 | the head is ready for the next exchange |
| `CALL` | in | host | 0 | high while the host sends its request |
| `ASK` | in | host | 0 | request bits |
| `TICK` | out | head | 0 | clock for both directions |
| `BACK` | out | head | 0 | high while the head sends its reply |
| `SAY` | out | head | 0 | reply bits |

From the end of its setup the head keeps its four wires at 0, except as described below.

## 3. Course of an exchange

1. **Ready.** When `transact` has been called and its values are loaded, the head raises `RDY`. `RDY` never rises before `transact` was called for that exchange, nor before the previous exchange is over (step 6). The host waits for `RDY` for as long as the whole run lasts (1,200,000 ticks for all exchanges together).
2. **Call.** The host raises `CALL` at least 60 ticks after `RDY` rose; there is no upper limit. `RDY` goes low after `CALL` rose (time R) and stays low until the next exchange is prepared. After the last exchange it stays low.
3. **Request.** After `CALL` rose, the head starts to pulse `TICK`. After each rise of `TICK` the host changes its wires once (time H):
   - while it still has bits to send, it puts the next bit on `ASK` and leaves `CALL` high. The first rise fetches the first bit;
   - on the rise after the last bit, it lowers `CALL` and sets `ASK` to 0. This is the **closing pulse** and it carries no bit.

   `ASK` and `CALL` then stay unchanged until after the next rise. So at the fall of each `TICK` pulse, `CALL` = 1 means that `ASK` holds a bit, and `CALL` = 0 means that the request has ended. A request of N bits takes exactly N + 1 pulses. The head completes the closing pulse with a normal high time and then leaves `TICK` low.
4. **Decision.** The head examines the request (section 6) and either replies or stays silent.
5. **Reply.** The head raises `BACK`, then gives exactly one `TICK` pulse for each reply bit. The host reads `SAY` at each **rise** of `TICK`. After the last pulse has fallen, the head lowers `BACK`. `SAY` is 0 whenever `BACK` is low; it may change at the same moment as `BACK`. `BACK` rises and falls once per reply.
6. **Over.** The exchange is over when `BACK` has fallen or, if there is no reply, when the closing pulse has fallen. Then `TICK`, `BACK` and `SAY` stay at 0 until `CALL` rises again. `transact` returns after the exchange is over. Any pause may follow.

### Times

| | from | to | min | nominal | max |
|---|---|---|---|---|---|
| R (head) | `CALL` rises | `RDY` falls | 0 | 100 | 300 |
| S (head) | `CALL` rises | first `TICK` rise | 40 | 80 | 150 |
| TH (head) | `TICK` rises | the same pulse falls, every pulse in both directions | 30 | 40 | 60 |
| TL (head) | `TICK` falls | next `TICK` rise within the same request or reply | 30 | 40 | 60 |
| H (host) | `TICK` rises | host changes `ASK` / `CALL` | 2 | 6 | 14 |
| **D (head)** | `CALL` falls | `BACK` rises | 60 | 110 | 150 |
| F (head) | `BACK` rises | first `TICK` rise of the reply | 30 | 40 | 60 |
| E (head) | last `TICK` fall of the reply | `BACK` falls | 20 | 40 | 60 |

`SAY` must be steady from 14 ticks before until 20 ticks after each `TICK` rise of the reply.

## 4. Messages
Fields are sent in the order given, without gaps. **Every field is sent with its most significant bit first.** Each message consists of a body followed by 12 check bits (section 5).

**Request body:** `kind` (3 bits), `hush` (1), `gate` (2), `tag` (4), then the payload.

| kind | name | payload | N (all bits, check included) |
|---|---|---|---|
| 1 | LOOK | none | 22 |
| 2 | NUDGE | `step` (8 bits, two's complement, -128 to 127) | 30 |
| 4 | FAN | `mask` (4 bits), then one `amount` (8 bits, unsigned) for each 1 in the mask, lowest gate first | 26 + 8 x (number of ones in `mask`) |
| 7 | SHUT | none | 22 |

In every mask bit number g (value 2^g) stands for gate g. `gate` has no meaning in FAN and SHUT; the head ignores it. `tag` is any number that the host chooses. A damaged request may have any length; the host never sends fewer than 8 or more than 60 bits.

**Reply body:** `code` (3 bits), `tag` (4), then the payload.

| case | payload | all bits, check included |
|---|---|---|
| code 0, LOOK | `opening` of the gate (8), `flow` (12) | 39 |
| code 0, NUDGE | opening before (8), opening after (8) | 35 |
| code 0, FAN or SHUT | `changed` (4), `total` (12) | 35 |
| code 1 to 5 | `detail` (8) | 27 |

`changed` is a mask of the gates whose opening is now different from before this request. `total` is the sum of all four openings after the request. `tag` repeats the request's tag, except with code 1, where it is 0.

## 5. Check bits: two combs
Number the bits of the body 0, 1, 2, ... in the order in which they are sent. The 12 check bits are A0 A1 A2 A3 A4 B0 B1 B2 B3 B4 B5 B6, sent in this order.

- Aj belongs to all body bits whose number leaves remainder j when divided by 5.
- Bj belongs to all body bits whose number leaves remainder j when divided by 7.

| | ones in each A group, Aj included | ones in each B group, Bj included |
|---|---|---|
| request | odd | even |
| reply | even | odd |

Example, a request: NUDGE, hush 0, gate 2, tag 9, step -6. The body is `010 0 10 1001 11111010` (18 bits). Its ones are the bits 1, 4, 6, 9, 10, 11, 12, 13, 14, 16.
- Ones by remainder of 5: 1, 4, 1, 1, 3. To make them odd: A = `01000`.
- Ones by remainder of 7: 1, 1, 2, 1, 2, 1, 2. To make them even: B = `1101010`.

The request is `010 0 10 1001 11111010 01000 1101010`, N = 30.

## 6. What the head does
The head keeps four openings. They are 0 after setup and last for the whole run. The values `locks` and `flow` are those of the current exchange.

The head goes through this list and takes the **first** case that applies:

| code | name | case | `detail` |
|---|---|---|---|
| 1 | DAMAGED | N is below 22, or the last 12 bits received are not the right check bits for the bits before them | N |
| 2 | UNKNOWN | `kind` is 0, 3, 5 or 6 | `kind` |
| 3 | MISFIT | N is not the length that section 4 gives for this kind; also a FAN with N below 26 | N |
| 4 | RANGE | NUDGE: opening + step is below 0 or above 100 | the 8 bits of `step` as received |
| | | FAN: `mask` is 0 | 0 |
| | | FAN: an amount is above 100 | the first such amount in sending order |
| 5 | LOCKED | NUDGE: the gate is locked. FAN: at least one gate in `mask` is locked | `locks` |
| 0 | DONE | everything else | (no detail) |

With code 1 to 5 no opening changes. With code 0:
- **LOOK** changes nothing. It is allowed for locked gates.
- **NUDGE** adds `step` to the opening of the gate.
- **FAN** sets each gate in `mask` to its amount; other gates keep their openings.
- **SHUT** sets every gate that is not locked to 0. Locked gates keep their openings, and this is not an error.

**Hush.** If `hush` is 1 and the request is not DAMAGED, the head sends **no reply**, whatever the code (2 to 5 included). It still carries out a request with code 0. A DAMAGED request is always answered, because its hush bit cannot be trusted. All requests with `hush` 0 are answered.

## 7. The user's side
`transact` is given a dict with exactly these keys:

| key | value |
|---|---|
| `locks` | int 0 to 15, mask of the locked gates |
| `flow` | int 0 to 4095, the present water flow |

It returns a dict with exactly these keys, whether or not a reply was sent:

| key | value |
|---|---|
| `code` | int 0 to 5 from section 6 |
| `bits` | int, N: the number of request bits received, check bits included, closing pulse not included |
| `kind` | int 0 to 7 as received; None with code 1 |
| `tag` | int 0 to 15 as received; None with code 1 |
| `hush` | int 0 or 1 as received; None with code 1 |
| `gates` | list of 4 ints: the openings of gates 0, 1, 2, 3 after this exchange |

## 8. A complete exchange
The openings are [0, 35, 40, 0]. `transact` is called with `{"locks": 1, "flow": 1234}`. All times are nominal, counted from the rise of `CALL`.

- `RDY` rises, and some time later the host raises `CALL` (0). `TICK` rises at 80, and the host puts the first bit on `ASK` at 86. `RDY` falls at 100, `TICK` at 120. The next rise is at 160, and so on every 80 ticks.
- The host sends the 30 bits of the example in section 5. Rise number 31, at 2480, is the closing pulse: `CALL` falls at 2486, `TICK` at 2520.
- The check bits are right, the length fits, 40 - 6 = 34 is in range, and gate 2 is not locked: code 0. Gate 2 now has the opening 34.
- `BACK` rises at 2596 with the first reply bit on `SAY`. The first `TICK` rise of the reply is at 2636.
- The reply body is code 0, tag 9, before 40, after 34: `000 1001 00101000 00100010`. Its ones are the bits 3, 6, 9, 11, 17, 21. By remainder of 5: 0, 3, 1, 1, 1, made even by A = `01111`. By remainder of 7: 1, 0, 1, 2, 1, 0, 1, made odd by B = `0101010`.
- The reply has 35 bits: `000 1001 00101000 00100010 01111 0101010`. The last rise is at 2636 + 34 x 80 = 5356, its fall at 5396, and `BACK` falls at 5436.
- `transact` returns `{"code": 0, "bits": 30, "kind": 2, "tag": 9, "hush": 0, "gates": [0, 35, 34, 0]}`.

If the host had lowered `CALL` after only 15 bits, the reply would have been code 1, tag 0, detail 15: `001 0000 00001111 01011 0101000` (27 bits), and the return value `{"code": 1, "bits": 15, "kind": None, "tag": None, "hush": None, "gates": [0, 35, 40, 0]}`.
