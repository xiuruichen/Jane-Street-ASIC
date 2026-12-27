# Hingewire: ordering doses from a pump head

## 1. Purpose
A dosing controller (**the device**) orders liquid from a pump head (**the peer**). The device sends an *order*. The pump head answers with an *offer* that quotes its stock, or puts the device off, or refuses for good. The device checks the stock against a reserve that only it knows, and closes the deal with a *seal*: take it or drop it. Damaged, outdated and missing answers are repaired by repeating the order.

One tick is 1/60 microsecond. All times are in ticks. Numbers starting with 0x are hexadecimal.

## 2. Wires

| Name | Kind | Driven by | Idle level | Carries |
|---|---|---|---|---|
| ORD | out | device, always | 0 | orders and seals |
| ANS | in | peer, always | 0 | answers |

There is no clock wire. From the end of its setup on, the device keeps ORD at 0 whenever it is not sending a frame.

## 3. Coding (the same in both directions)
A frame is a **herald** followed by **cells**. Each cell carries one pair of bits.

- **Herald:** the wire rises from idle, stays high for 320 ticks and falls. This falling edge is called **F**. All later edges of the frame are placed from F.
- **Cells:** cell i (i = 0, 1, 2, ...) begins at F + 64 + 160·i and is 160 ticks long. The wire **toggles exactly once** in each cell. A pair of value p (0 to 3) toggles it 32·(p+1) ticks after the beginning of the cell:

  toggle of cell i = F + 64 + 160·i + 32·(p+1)

  Only the place of the toggle carries information, not its direction. The wire is low after F, so the toggle is a rise in cells 0, 2, 4, ... and a fall in cells 1, 3, 5, ...
- **Bytes:** a byte takes four cells, the most significant pair first (bits 7-6, 5-4, 3-2, 1-0). Bytes are sent in the order of section 4. Numbers of 16 bits are sent with the high byte first.
- **End:** a frame has an even number of cells, so its last toggle is a fall and leaves the wire idle. This toggle is "the last edge" of the frame. There is no end mark.

Example: 0x15 has the pairs 0, 1, 1, 1. As the first byte of a frame it gives a rise at F+96, a fall at F+288, a rise at F+448 and a fall at F+608.

## 4. Frames

| Frame | Wire | Data bytes | Check | Cells | Salt |
|---|---|---|---|---|---|
| order | ORD | 5 | 2 bytes | 28 | 1000 |
| answer | ANS | 4 | 2 bytes | 24 | 2000 |
| seal | ORD | 2 | 2 bytes | 16 | 3000 |

"High" and "low" are the upper and lower four bits of a byte.

**Order**
- byte 0: high = action, low = channel
- byte 1: high = seq, low = try number (1 for the first order of an exchange, then 2, 3, 4)
- bytes 2, 3: volume
- byte 4: rate

**Answer**
- byte 0: high = verdict, low = seq of the order that it answers
  - verdict 5 = OFFER, 9 = WAIT, 14 = NEVER
- byte 1: with OFFER the ticket, with NEVER the reason, with WAIT without meaning
- bytes 2, 3: with OFFER and NEVER the stock, with WAIT without meaning

**Seal**
- byte 0: high = 12 for TAKE or 6 for DROP, low = seq
- byte 1: the ticket of the offer

## 5. Check rule
Let n be the number of data bytes and b0, b1, ... the data bytes. Byte i has the weight 7 + 12·i, so the weights are 7, 19, 31, 43, 55.

- c = (salt + 7·b0 + 19·b1 + 31·b2 + ...) mod 4093
- check field = 4096·n + c, a 16-bit number sent after the data bytes, high byte first

Example, an order with the data bytes 0x15 0x91 0x04 0xB0 0x28 (21, 145, 4, 176, 40):
1000 + 147 + 2755 + 124 + 7568 + 2200 = 13794; 13794 mod 4093 = 1515; 4096·5 + 1515 = 21995 = 0x55EB. The bytes sent after the data are 0x55 0xEB.

## 6. Times

| Time | Measured from, to | Min | Nominal | Max |
|---|---|---|---|---|
| Herald, both sides | rise to F | 312 | 320 | 328 |
| Every toggle, both sides | F to the toggle, against its place in section 3 | -8 | 0 | +8 |
| Answer delay of the peer | last edge of the order to the rise of ANS | 200 | 400 | 800 |
| **Reaction** of the device to an answer | last edge of the answer to the rise of ORD | 120 | 300 | 480 |
| **Repeat after silence** | last edge of the order to the rise of ORD | 1500 | 1700 | 1900 |

Toggle errors do not add up, because every place is counted from F. The first order of an exchange may start at any time from the call of `transact` until 100,000 ticks after it; then the peer gives up.

A run has 8 exchanges and must be finished within 1,200,000 ticks, pauses included. Eight first orders that each start 100,000 ticks after the call, with all other times at their maximum, take about 1,040,000 ticks of this. That includes 3000 ticks from the end of each exchange to the next call of `transact`.

## 7. The exchange
The device starts exchange k once `transact` is called for it, by sending the order with try number 1. After each order, exactly one of these cases occurs:

1. **OFFER** (sound answer). The device sends one seal within the reaction time.
   - It is TAKE if the action is 1 or 2 **and** stock >= volume + reserve. The sum can be as large as 131070 and must not be cut to 16 bits.
   - In all other cases it is DROP. With action 3 the seal is always DROP.
   - The exchange is over with the last edge of the seal. The peer does not answer a seal.
2. **NEVER** (sound answer). The device sends nothing more. The exchange is over.
3. **WAIT** (sound answer). This try has failed.
4. **Unsound answer.** This try has failed, and nothing in the answer is used. An answer is unsound if its check field is wrong, or its seq is not the seq of this exchange, or its verdict is not 5, 9 or 14. Each of these three faults alone makes it unsound, whatever the rest of the answer says: a NEVER with a wrong seq does not end the exchange, and an answer with an unknown verdict is not a refusal.
5. **Silence:** ANS does not rise within 800 ticks after the last edge of the order. This try has failed.

**When a try has failed** and it was try 1, 2 or 3, the device sends the order again with the try number raised by one and the check field to match. All other data bytes stay the same. It starts within the reaction time after an answer (cases 3 and 4), or within the time for a repeat after silence (case 5). All kinds of failure share the one try number.

**When try 4 has failed,** the device sends nothing more and the exchange is over; after silence it is over 1000 ticks after the last edge of the order. There are never more than four orders in an exchange.

Every answer has the right number of cells, and its toggles are within the tolerance. Damage shows only as wrong pair values. ANS never moves except for an answer. The device keeps ORD low from the last edge of an order until it reacts, and between exchanges.

## 8. What the user hands over and gets back
`transact` receives a dict with these keys, all plain int:

| Key | Range | Meaning |
|---|---|---|
| action | 1 to 3 | 1 = dose, 2 = flush, 3 = probe (only asks for the stock) |
| channel | 0 to 15 | outlet |
| seq | 0 to 15 | number of this exchange, used in all its frames |
| volume | 0 to 65535 | amount ordered |
| rate | 0 to 255 | speed of delivery |
| reserve | 0 to 65535 | stock that must remain; never sent |

`transact` returns after the exchange is over. It always returns a dict with exactly these five keys:

| End of the exchange | "result" | "tries" | "ticket" | "stock" | "reason" |
|---|---|---|---|---|---|
| seal TAKE sent | "taken" | n | ticket | stock | None |
| seal DROP sent | "dropped" | n | ticket | stock | None |
| NEVER received | "refused" | n | None | stock | reason |
| try 4 failed | "lost" | 4 | None | None | None |

n is the number of orders sent in this exchange, 1 to 4. Ticket (0 to 255), stock (0 to 65535) and reason (0 to 255) are plain int, taken from the sound answer that ended the exchange.

## 9. A complete exchange
Handed over: `{"action": 1, "channel": 5, "seq": 9, "volume": 1200, "rate": 40, "reserve": 500}`

| Step | Wire | Bytes (hexadecimal) | Meaning |
|---|---|---|---|
| 1 | ORD | 15 91 04 B0 28 55 EB | order, try 1; its last edge is at F+4512 |
| 2 | ANS | 99 11 22 33 49 F4 | WAIT, starts 200 to 800 after the last edge of step 1 |
| 3 | ORD | 15 92 04 B0 28 55 FE | order, try 2, starts 120 to 480 after the last edge of step 2 |
| 4 | ANS | 59 C3 06 A4 45 07 | OFFER, ticket 0xC3 = 195, stock 0x06A4 = 1700 |
| 5 | ORD | C9 C3 2F B3 | seal TAKE, because 1700 >= 1200 + 500; starts 120 to 480 after the last edge of step 4 |

Returned: `{"result": "taken", "tries": 2, "ticket": 195, "stock": 1700, "reason": None}`
