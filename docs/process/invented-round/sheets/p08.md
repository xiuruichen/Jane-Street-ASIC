# PARLEY: power bargaining between a supply station and a load

## 1. Purpose
A supply station (**the device**, which you build) feeds plug-in loads. Before a load gets power, the station asks what it wants and names a ceiling. The load (**the peer**) answers with a wish, or says that it is content. The station then settles a wish with a verdict and, if it grants power, pulses the gate of the soft-start switch. Everything runs over one shared data wire without a clock.

All times are in ticks (60 ticks = 1 microsecond). All numbers are unsigned unless stated otherwise. `0x` marks hexadecimal.

## 2. Wires

| Name | Kind | Driven by | Idle level |
|---|---|---|---|
| `LINE` | `bidir0` | device and peer in turn | 0 (rests at 0 while nobody drives it) |
| `GATE` | `out` | device only, always | 0 |

There is no ready wire. From the end of its setup on, the device keeps `GATE` at 0 and does not drive `LINE`, except as described below.

## 3. Coding
A message is a **herald** followed by N **intervals**, one per bit. N is always even.

- The herald is a high level on `LINE`. It starts with the rising edge that begins the message ("first edge") and ends with a falling edge.
- Every interval is the time from one edge to the next edge. The level alternates: interval 1 is low, interval 2 is high, and so on. Interval N is high. The falling edge that ends it is the **last edge** of the message.
- An interval has one of three lengths, S, M or L. **Two neighbouring intervals never have the same length.** The bit is told by the step from the previous length to the new one:

| Previous length | bit 0: new length | bit 1: new length |
|---|---|---|
| S | M | L |
| M | L | S |
| L | S | M |

- For interval 1 the previous length counts as L, in every message.

Fields are sent in the order of the tables in section 5, each with its **lowest bit first**.

## 4. Times

| Time | Measured | Min | Nominal | Max |
|---|---|---|---|---|
| Herald (both senders) | first edge to the next falling edge | 220 | 240 | 260 |
| S (both senders) | edge to next edge | 48 | 60 | 72 |
| M (both senders) | edge to next edge | 88 | 100 | 112 |
| L (both senders) | edge to next edge | 128 | 140 | 152 |
| Release (both senders) | last edge of the message to the sender ceasing to drive `LINE` | 20 | 40 | 60 |
| Peer's answer | last edge of ASK to first edge of WANT or CONTENT | 200 | 600 | 2000 |
| **Verdict deadline** | last edge of WANT to first edge of VERDICT | 150 | 300 | 480 |
| Gate delay | last edge of VERDICT to rising edge of `GATE` | 200 | 300 | 400 |
| Gate pulse | rising to falling edge of `GATE` | G - 20 | G = 240 + 40 x soft | G + 20 |
| Pause | end of an exchange (section 6) to first edge of the next ASK | 300 | any | see below |

The first edge of every ASK comes at most 100,000 ticks after `transact` was called for it; then the peer gives up. All exchanges of a run together, with the waits and pauses between them, take at most 1,200,000 ticks. A run has nine exchanges, so there is room for the longest wait before every ASK.

**Handover.** The sender drives `LINE` without interruption from the first edge of its message until the release. The device may begin to drive `LINE` low up to 40 ticks before its first edge, no earlier. At all other times the device does not drive `LINE`, not even low.

## 5. Messages

| Message | Sender | Fields in order (bits) | N |
|---|---|---|---|
| ASK | device | kind = 0 (2), slot (4), ceiling (8), turn (4), check (8) | 26 |
| WANT | peer | kind = 1 (2), most (8), least (8), soft (4), check (8) | 30 |
| CONTENT | peer | kind = 2 (2), heat (8), check (8) | 18 |
| VERDICT | device | kind = 3 (2), result (2), amount (8), check (8) | 20 |

- **slot**: 0 to 15, the load that is asked. **ceiling**: 1 to 254, the most power the station can give.
- **turn**: counts verdicts. It is 13 in the first ASK after setup. After each exchange in which the device sent a VERDICT, it is one higher in the next ASK; after 15 comes 0. An exchange that ended with CONTENT does not change it.
- **most**, **least**: the power the load would like and the least it can use; 1 <= least <= most <= 255. **soft**: 0 to 15, sets the gate pulse.
- **heat**: temperature of the load in degrees, -128 to 127, as an 8-bit two's complement number.
- **result** and **amount** follow from the WANT, by the first line that applies:

| Condition | result | amount | Name |
|---|---|---|---|
| most <= ceiling | 0 | most | full |
| least <= ceiling | 1 | ceiling | trimmed |
| otherwise | 2 | least - ceiling (what is missing) | deferred |

### Check
The check is a cyclic code of 8 bits with the polynomial x^8 + x^7 + x^5 + x^4 + x + 1. It covers all bits of the message before the check field, in the order sent. With an 8-bit register R, for each bit b:

1. x = (lowest bit of R) XOR b
2. shift R right by one place (a 0 enters at the top)
3. if x is 1: R = R XOR `0xCD`

R after the last covered bit is the check. It is not inverted, and it is sent lowest bit first like any field. The **start value** of R chains the messages of one exchange:

- ASK: `0x5C`
- WANT and CONTENT: the check of the ASK of this exchange
- VERDICT: the check of the WANT of this exchange

**Example.** ASK with slot 5, ceiling 90, turn 13. Covered bits as sent: `00 1010 01011010 1011`. R starts at `5C` and becomes, after each bit: `2E 17 0B C8 A9 99 81 40 20 DD 6E 37 1B C0 AD 9B 4D 26`. The check is `0x26`, sent as `01100100`.

## 6. The exchange
1. When `transact` is called, the device sends ASK.
2. The peer answers with WANT or CONTENT. The device recognises which, and thus the length, by the kind.
3. After **CONTENT** the device sends nothing and `GATE` stays 0. The exchange ends with the last edge of CONTENT.
4. After **WANT** the device sends VERDICT within the verdict deadline.
   - Result 0 or 1: the device then gives one pulse on `GATE` with the gate delay and gate pulse of section 4. The exchange ends with the falling edge of `GATE`.
   - Result 2: `GATE` stays 0. The exchange ends with the last edge of VERDICT.

Nothing else happens on the wires: no further edges on `LINE` or `GATE`, during or between exchanges.

**Errors.** PARLEY has no error handling. The peer always answers every correct ASK, in time, with a valid message and a correct check. The device need not verify the check it receives, and there are no repeats, refusals or time-outs.

## 7. Interface to the user
Exchange dict: `{"slot": int 0..15, "ceiling": int 1..254}`.

`transact` must not return before the exchange has ended as defined in section 6: after the last edge of CONTENT, after the last edge of a VERDICT with result 2, or after the falling edge of `GATE` for results 0 and 1. It returns a dict with exactly these keys:

| Case | Return value |
|---|---|
| WANT, result 0 | `{"outcome": "full", "most": int, "least": int, "soft": int, "amount": int}` |
| WANT, result 1 | the same keys with `"outcome": "trimmed"` |
| WANT, result 2 | the same keys with `"outcome": "deferred"` |
| CONTENT | `{"outcome": "content", "heat": int}`, heat signed, -128 to 127 |

`most`, `least` and `soft` are as received; `amount` is as sent in the VERDICT.

## 8. A complete exchange
First exchange after setup, exchange dict `{"slot": 5, "ceiling": 90}`, all times nominal, tick 0 = first edge of ASK. The bar separates the check.

| Tick | Event |
|---|---|
| 0 | ASK begins: slot 5, ceiling 90, turn 13, check `0x26` |
| 2680 | last edge of ASK; the device releases `LINE` at 2720 |
| 3280 | WANT begins: most 120, least 60, soft 3, check `0xAA` |
| 6560 | last edge of WANT; the peer releases `LINE` at 6600 |
| 6860 | VERDICT begins: result 1, amount 90, check `0x9D` |
| 9020 | last edge of VERDICT; the device releases `LINE` at 9060 |
| 9320 | `GATE` rises |
| 9680 | `GATE` falls (240 + 40 x 3 = 360 ticks); the exchange is over |

Bits and interval lengths after the herald:

- ASK: `00 1010 01011010 1011 | 01100100`
  S M S M S M L M L M S M S M S M S L | S L M L S L S M
- WANT: `10 00011110 00111100 1100 | 01010101`
  M L S M L M S L M L S M S L M S M L M S M L | S L S L S L S L
- VERDICT: `11 10 01011010 | 10111001`
  M S L S M S M S L S L S | L S L M S M L M

`transact` returns `{"outcome": "trimmed", "most": 120, "least": 60, "soft": 3, "amount": 90}`. The next ASK carries turn 14.
