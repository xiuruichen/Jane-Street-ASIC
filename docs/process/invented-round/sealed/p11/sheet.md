# LADLE: link between a dosing hub and a metered cartridge

## 1. Purpose

A dosing machine (the **hub**) holds exchangeable cartridges of liquid. Each **cartridge** knows how much it still holds and carries a small card of data. Over LADLE the hub asks for permission to draw an amount, reads the card, leaves notes and announces the time. You build the **cartridge**.

The hub starts every exchange, but the cartridge makes the clock. Both sides share one data wire and take turns on it *within every clock period*: the high half of each beat belongs to the hub, the low half to the cartridge. So while the hub sends its request, the cartridge sends standing data (the **hail**) at the same time. A single check byte at the end of the reply covers everything that both sides sent.

All numbers written 0x.. are hexadecimal. One tick is 1/60 microsecond. All times are in ticks.

## 2. Wires

| Name | Kind | Driven by | Idle level | Use |
|---|---|---|---|---|
| `BEAT` | `out` | cartridge | 0 | clock |
| `LINE` | `od` | both; each side only pulls it low or lets it go | 1 (pull-up) | data, start, seal |
| `RDY` | `out` | cartridge | 0 | cartridge is ready for the next exchange |

From the end of its setup on, the cartridge keeps `BEAT` low, `RDY` low and `LINE` let go, except where this sheet says otherwise.

## 3. Bits, beats and bytes

A **beat** is one high half of `BEAT` followed by one low half. It starts with the rising edge.

- **High half: the hub's bit.** The hub pulls `LINE` low for a 1 and lets it go for a 0.
- **Low half: the cartridge's bit.** The cartridge pulls `LINE` low for a 1 and lets it go for a 0. It must let go again after the next rising edge, also when its next bit is a 1.

So on `LINE`, **low means 1 and high means 0**, for both sides. Eight beats carry one byte in each direction, **least significant bit first**. Values of 16 bits are sent as two bytes, **low byte first**. Bytes follow each other without a pause: the limits for the two halves also hold between bytes.

## 4. Course of an exchange

1. **Ready.** Once `transact` has been called and all values are loaded, the cartridge sets `RDY` high.
2. **Knock.** At least 100 ticks later the hub pulls `LINE` low and keeps it low until the first beat starts.
3. **Request.** The cartridge sets `RDY` low and gives 8 beats for the header byte of the request, then 8 beats for each body byte that the header announces. The hub's halves carry the request, the cartridge's halves carry the hail.
4. **Seal.** `BEAT` stays low. The hub pulls `LINE` low once and lets it go. The rising edge of `LINE` at the end of the seal is the end of the request.
5. **Reply.** If the request is a TELL, the cartridge does nothing more: `BEAT` stays low and `LINE` is let go. After any other request it gives 8 beats for each byte of the reply. Its low halves carry the reply. The hub leaves `LINE` alone during the whole reply.

**End of the exchange.** After a TELL, the exchange is over with the rising edge of `LINE` at the end of the seal, not with the last beat. After any other request it is over with the end of the last low half of the reply, which is 48 to 100 ticks after the last falling edge of `BEAT`. `transact` must not return before the exchange is over. `RDY` stays low during the seal and the reply, and until `transact` has been called for the next exchange.

## 5. Times

Kept by the cartridge:

| Time | From | To | Min | Nominal | Max |
|---|---|---|---|---|---|
| `RDY` low | falling edge of `LINE` (knock) | falling edge of `RDY` | 0 | 40 | 300 |
| First beat | falling edge of `LINE` (knock) | first rising edge of `BEAT` | 60 | 200 | 600 |
| High half | rising edge of `BEAT` | next falling edge of `BEAT` | 48 | 60 | 80 |
| Low half | falling edge of `BEAT` | next rising edge of `BEAT` in the same message | 48 | 60 | 100 |
| Last low half of the reply | last falling edge of `BEAT` | end of the exchange (no edge on `BEAT`) | 48 | 60 | 100 |
| Pull for a 1 | falling edge of `BEAT` | cartridge pulls `LINE` low | 0 | 8 | 16 |
| Let go after a 1 | next rising edge of `BEAT` | cartridge lets `LINE` go | 0 | 8 | 16 |
| Let go after a 1 in the **last** beat of the request or reply | falling edge of `BEAT` in that beat | cartridge lets `LINE` go | 48 | 60 | 100 |
| **Reply time** | rising edge of `LINE` (end of the seal) | first rising edge of `BEAT` of the reply | 60 | 100 | 140 |

Between its pull and its letting go the cartridge holds `LINE` low without a break. For a 0 it does not touch `LINE`.

Kept by the hub:

| Time | From | To | Min | Nominal | Max |
|---|---|---|---|---|---|
| Knock | rising edge of `RDY` | falling edge of `LINE` | 100 | 800 | none |
| Hub's bit appears | rising edge of `BEAT` | `LINE` pulled low or let go by the hub | 4 | 10 | 20 |
| Hub's bit ends | falling edge of `BEAT` | hub lets `LINE` go | 4 | 10 | 20 |
| Seal begins | last falling edge of `BEAT` of the request | falling edge of `LINE` | 130 | 180 | 300 |
| Seal length | falling edge of `LINE` | rising edge of `LINE` | 60 | 80 | 120 |

The hub's bit is therefore steady from 20 ticks after the rising edge of `BEAT` until 4 ticks after the falling edge. If the first bit of the request is a 1, `LINE` simply stays low from the knock into the first beat.

The hub waits for `RDY` as long as necessary, but a session of ten exchanges must be over within 1,200,000 ticks.

## 6. Request (hub to cartridge, 2 to 5 bytes)

Header byte: bits 1..0 **kind**, bits 4..2 **tag** (0 to 7, any value), bits 7..5 **count** of body bytes.

| Kind | Name | Count | Body |
|---|---|---|---|
| 0 | LOOK | 1 | `from`, 0 to 5: first byte of the card that is wanted |
| 1 | DRAW | 2 | `amount`, 16 bits, 1 to 65535 |
| 2 | NOTE | 1 to 4 | that many bytes of text, each 0 to 255 |
| 3 | TELL | 2 | `time`, 16 bits, 0 to 65535 |

## 7. Hail (cartridge to hub, during the request)

The hail has as many bytes as the request. It is the beginning of this row of five bytes, taken from the values of the exchange:

`badge`, low byte of `stock`, high byte of `stock`, `heat`, `wear`

A request of 2 bytes thus gets `badge` and the low byte of `stock`; one of 5 bytes gets all five.

## 8. Reply (cartridge to hub, 2 to 8 bytes)

Header byte, then the body, then the check byte. Header: bits 1..0 **verdict**, bits 4..2 the **tag** of the request, bits 7..5 **count** of body bytes (the check byte is not counted).

| Request | Verdict | Count | Body |
|---|---|---|---|
| LOOK | 0 CARD | 6 - `from` | `card[from]` to `card[5]`, in this order |
| DRAW, `amount` greater than `stock` | 1 SHORT | 2 | `amount` - `stock`, 16 bits |
| DRAW, `amount` less than or equal to `stock` | 2 GRANT | 2 | `stock` - `amount`, 16 bits |
| NOTE | 3 KEPT | 0 | none |
| TELL | | | **no reply at all** |

`stock` is always the value given for this exchange. The cartridge does not carry a remainder over to the next exchange.

## 9. Check byte

A cyclic code of 8 bits with the polynomial x^8 + x^7 + x^6 + x^3 + x + 1. In the bit order of the wire (least significant bit first) it is computed like this:

- Start of every exchange: `c = 0x6D`.
- For each byte `b`: `c = c XOR b`; then eight times: if the lowest bit of `c` is 1, `c = (c >> 1) XOR 0xD3`, otherwise `c = c >> 1`.
- There is no final inversion. The check byte is `c`, sent least significant bit first like every other byte.

The bytes are taken in this order: request byte 0, hail byte 0, request byte 1, hail byte 1, and so on to the end of the request; then the header of the reply; then the body of the reply.

**Example.** Request `55 78 00`, hail `3C F4 01`, reply header and body `56 7C 01`:

| Byte | 55 | 3C | 78 | F4 | 00 | 01 | 56 | 7C | 01 |
|---|---|---|---|---|---|---|---|---|---|
| `c` afterwards | 0D | 3B | B0 | 3F | 82 | D9 | F1 | 60 | **7C** |

The check byte is 0x7C.

## 10. Errors

The cartridge has no error handling. The request has no check field of its own. The hub finds every transmission error, in either direction, through the check byte of the reply, and deals with it itself. The hub always sends complete requests with the kinds, counts and values of section 6 and gives as many bits as the header announces. It never knocks while `RDY` is low. No other cases occur. SHORT is a normal reply, not an error.

## 11. Values given to and returned by `transact`

The exchange dict has exactly these keys:

| Key | Value |
|---|---|
| `badge` | int, 0 to 255 |
| `stock` | int, 300 to 60000 |
| `heat` | int, 0 to 255 |
| `wear` | int, 0 to 255 |
| `card` | list of 6 ints, each 0 to 255 |

`transact` returns a dict with exactly the keys shown. All values are ints, except `kind` (str) and `text` (list of int, in the order received).

| Request | Return value |
|---|---|
| LOOK | `{"kind": "look", "tag": tag, "from": from}` |
| DRAW | `{"kind": "draw", "tag": tag, "amount": amount, "granted": g}` with `g` = 1 after GRANT and 0 after SHORT |
| NOTE | `{"kind": "note", "tag": tag, "text": [bytes of the body]}` |
| TELL | `{"kind": "tell", "tag": tag, "time": time}` |

## 12. A complete exchange

Given: `{"badge": 0x3C, "stock": 500, "heat": 71, "wear": 9, "card": [1, 2, 3, 4, 5, 6]}`. The hub wants to draw 120 with tag 5. All times are nominal.

- The cartridge sets `RDY` high. 800 ticks later the hub pulls `LINE` low. Call this tick 0.
- Tick 40: `RDY` goes low. Tick 200: first rising edge of `BEAT`.
- 24 beats of 120 ticks follow. The hub sends `55 78 00`: header 0x55 = kind 1, tag 5, count 2; amount 0x0078 = 120. In the same beats the cartridge sends `3C F4 01`: badge 0x3C, stock 0x01F4 = 500.
  In the first eight beats the hub's bits are 1 0 1 0 1 0 1 0 and the cartridge's bits are 0 0 1 1 1 1 0 0.
- Tick 3020: last falling edge of the request. The last bit of the hail is 0, so the cartridge does not touch `LINE`.
- Tick 3200 to 3280: seal, `LINE` is low.
- Tick 3380: first rising edge of the reply. 120 is not more than 500, so the cartridge sends `56 7C 01 7C` in 32 beats: header 0x56 = verdict 2 (GRANT), tag 5, count 2; 500 - 120 = 380 = 0x017C; check byte 0x7C.
- Tick 7160: last falling edge of `BEAT`. Tick 7220: the exchange is over. `RDY` stays low.
- `transact` returns `{"kind": "draw", "tag": 5, "amount": 120, "granted": 1}`.
