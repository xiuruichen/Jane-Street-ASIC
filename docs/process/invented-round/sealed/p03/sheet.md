# Tricklet: a bargaining link between a dosing controller and a reagent cartridge

## 1 Purpose
A dosing controller (**the device**, which you build) asks a cartridge (**the peer**) for an amount of liquid. The cartridge offers what it can give, or says that it is busy. The controller then takes the offer, leaves it, or asks to hear a damaged answer again. The cartridge sometimes does not answer at all.

One tick is 1/60 microsecond. All times are in ticks. `0x` marks hexadecimal numbers.

## 2 Wires

| Name | Kind | Driven by | Idle level |
|---|---|---|---|
| L | out | device, always | 0 |
| A, B, C | bidir0 | device and peer in turn | 0 (rests at 0 while nobody drives) |

L is high for the whole of an exchange and low otherwise. The **state** of the link is the number S = A + 2·B + 4·C (0 to 7).

## 3 Steps
A message is a series of **steps**. Each step changes the state to a different one, so one, two or three wires change together. There is no clock.

- All wires that change in one step do so within 4 ticks of the first one. This holds for both sides. The state is valid from 8 ticks after the first edge of a step until the next step.
- The time of a step is the time of its first edge.

Every message, in either direction, has three parts:

1. **Head**, two steps. Device: state 0 → 5 → 2. Peer: state 0 → 2 → 5.
2. **Data**, one step for every two bits (a **pair**, value v = 0 to 3). The pairs of a message are numbered i = 0, 1, 2, … from the first pair after the head, starting again at 0 in every message.
   - i even: new state = (old state + 1 + v) mod 8
   - i odd: new state = (old state + 4 + v) mod 8

   So a data step advances the state by 1 to 4 when i is even, and by 4 to 7 when i is odd. Any other advance is **illegal**.
3. **Tail**, two steps. First to state 7, or to state 5 if the state is already 7. Then to state 0.

Bytes are sent in the order listed. Each byte is sent as four pairs, lowest pair first: bits 1..0, then 3..2, 5..4, 7..6. The higher bit of a pair has weight 2. Numbers of 16 bits are sent low byte first.

## 4 Messages
Byte 0 is always 16·kind + tag. The last two bytes are the check field (section 5), low byte first.

| Message | From | Kind | Bytes 1 onwards, before the check field | Total bytes | Total steps |
|---|---|---|---|---|---|
| ASK | device | 0x6 | well; want (16 bits) | 6 | 28 |
| OFFER | peer | 0x5 | amount offered (16 bits); lot; stock | 7 | 32 |
| BUSY | peer | 0x9 | waiting time (16 bits); cause; stock | 7 | 32 |
| TAKE | device | 0xC | amount taken (16 bits) | 5 | 24 |
| LEAVE | device | 0x3 | shortfall (16 bits) = least − amount offered | 5 | 24 |
| AGAIN | device | 0xA | none | 3 | 16 |

The tag of every message from the device is the `tag` of the exchange. Amounts are in nanolitres. Lot and cause are 0 to 255, stock is 0 to 100, amount offered and waiting time are 0 to 65535.

**Every** message from the peer has 7 bytes and 32 steps, whatever its kind and even if it is damaged. It always has a correct head and tail, and the peer never stops in the middle of one.

## 5 Check field
A cyclic code of 16 bits over all bytes before the check field. Polynomial x^16 + x^15 + x^13 + x^11 + x^9 + x^8 + x^6 + x^3 + x^2 + 1. Start value 0x7E19. Lowest bit of each byte first. No final inversion.

In numbers: R = 0x7E19. For each byte: R = R xor byte; then eight times: if bit 0 of R is 1, R = (R >> 1) xor 0xB2D5, otherwise R = R >> 1. The check field is R.

Example: bytes 67 12 DC 05 (hexadecimal). R after each byte: 0x46A8, 0xECA4, 0xCCCB, 0x5040. The check field is 0x5040, sent as the bytes 40 50.

## 6 The exchange
1. The device raises L, then sends ASK.
2. The peer answers with one message, or not at all.
3. The device judges the answer in this order. The first line that fits applies.

| Answer | What the device does | `result` |
|---|---|---|
| None | Sends nothing, lowers L (time T7) | `"silent"` |
| Damaged (a data step is illegal, or the check field is wrong), first time in this exchange | Sends AGAIN. The peer then answers once more or not at all; go to 3 with that second answer | – |
| Damaged, second time in this exchange | Sends nothing, lowers L (T6) | `"damaged"` |
| Tag differs from the tag of the exchange (whatever the kind, so also in a BUSY), or kind is neither OFFER nor BUSY | Sends nothing, lowers L (T6) | `"stray"` |
| BUSY | Sends nothing, lowers L (T6) | `"busy"` |
| OFFER, amount offered ≥ least | Sends TAKE with the smaller of `want` and the amount offered, then lowers L (T6) | `"taken"` |
| OFFER, amount offered < least | Sends LEAVE, then lowers L (T6) | `"declined"` |

The second answer may have other contents than the first. Nothing from a damaged answer is used. The peer does not answer TAKE or LEAVE. AGAIN is sent at most once in an exchange.

## 7 Times

| | What | From | To | Min | Nominal | Max |
|---|---|---|---|---|---|---|
| T1 | Start | L rises | first edge of ASK | 60 | 120 | 200 |
| T2 | Step time, both sides, in all parts of a message | first edge of a step | first edge of the next step | 50 | 60 | 70 |
| T3d | Device lets go of A, B, C | last edge of its message | release | 10 | 24 | 40 |
| T3p | Peer lets go of A, B, C | last edge of its message | release | 10 | 20 | 30 |
| T4 | Peer's answer | last edge of ASK or AGAIN | first edge of the answer | 100 | 300 | 600 |
| T5 | **Device's reply** (TAKE, LEAVE, AGAIN) | last edge of the answer | first edge of the reply | 40 | 95 | 150 |
| T6 | End of the exchange | last edge of the last message, from either side | L falls | 40 | 95 | 150 |
| T7 | End when there is no answer | last edge of ASK or AGAIN | L falls | 800 | 900 | 1000 |
| T8 | Pause | L falls | L rises again | 400 | – | – |

"Last edge" is the last edge of any wire in the last step of the message.

**Handover of A, B and C.** The sender drives all three wires from the first step of its message until it lets go (T3), also those that do not change. In the last state all three are 0, so letting go changes no level. The device may begin to drive the wires, at level 0, before its first step: for ASK from the rise of L on, for a reply from 40 ticks after the last edge of the answer on. At all other times the device does not drive A, B or C. Both sides never drive at once.

L changes only as described: it rises once and falls once in each exchange. While L is low nothing is sent.

The device starts exchange k (L rises) after `transact` was called for it, and at most 100,000 ticks after that call; then the peer gives up waiting. This limit holds for each exchange separately, and the pause T8 counts towards it where it is still running at the call.

## 8 What the user passes and gets back
The exchange dict has these keys, all plain int:

| Key | Range | Meaning |
|---|---|---|
| `tag` | 0 to 15 | tag of this exchange |
| `well` | 0 to 255 | target well, sent in ASK |
| `want` | 2 to 65535 | amount wanted, sent in ASK |
| `least` | 1 to `want` − 1 | smallest acceptable amount; never sent as such |

`transact` returns after L has fallen. It returns a dict with exactly these five keys:

| `result` (str) | `amount` | `code` | `stock` | `tries` |
|---|---|---|---|---|
| `"taken"` | amount taken, as sent in TAKE | lot | stock | 1 or 2 |
| `"declined"` | amount offered | lot | stock | 1 or 2 |
| `"busy"` | waiting time | cause | stock | 1 or 2 |
| `"stray"` | None | None | None | 1 or 2 |
| `"silent"` | None | None | None | 1 or 2 |
| `"damaged"` | None | None | None | 2 |

`tries` is 2 if AGAIN was sent in this exchange, otherwise 1. All values other than `result` and None are plain int.

## 9 A complete exchange
Exchange dict: `{"tag": 7, "well": 18, "want": 1500, "least": 900}`. All times nominal; time 0 is the rise of L. Bytes are hexadecimal.

| Time | Event |
|---|---|
| 0 | L rises |
| 120 | Device begins ASK, bytes 67 12 DC 05 40 50. States: head 5 2; data 6 3 6 3, 6 2 4 0, 1 0 2 1, 3 0 1 5, 6 2 3 0, 1 5 7 4; tail 7 0 |
| 1740 | Last edge of ASK |
| 1764 | Device lets go of A, B, C |
| 2040 | Peer begins OFFER: 1200 nl, lot 42, stock 63; bytes 57 B0 04 2A 3F FA 51. States: head 2 5; data 1 6 0 5, 6 2 6 4, 5 2 3 7, 2 0 3 7, 3 2 6 2, 5 3 7 6, 0 4 6 3; tail 7 0 |
| 3900 | Last edge of OFFER |
| 3920 | Peer lets go |
| 3995 | 1200 ≥ 900, so the device begins TAKE with 1200 (the smaller of 1500 and 1200), bytes C7 B0 04 64 7C. States: head 5 2; data 6 3 4 3, 4 0 4 2, 3 0 1 5, 6 3 6 3, 4 3 7 4; tail 7 0 |
| 5375 | Last edge of TAKE |
| 5399 | Device lets go |
| 5470 | L falls |

`transact` returns `{"result": "taken", "amount": 1200, "code": 42, "stock": 63, "tries": 1}`.
