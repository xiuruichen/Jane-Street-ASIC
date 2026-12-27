# CASKET: reserving a dose from a smart cartridge over one wire

## 1. Purpose

A dispensing head (the **device**, which you build) draws liquid from a replaceable cartridge (the **peer**). Before each dose the head asks the cartridge for an amount. The cartridge offers what it can give, or refuses. The head takes the offer or passes on it. If an answer arrives damaged, the head asks for it again. The device starts every exchange.

## 2. Wire and times

| Wire | Kind | Driven by | Idle level |
|---|---|---|---|
| `LINE` | `od` (shared, pull-up) | both; each side only pulls low or lets go | 1 (both let go) |

There is no clock wire and no ready wire. One tick is 1/60 µs. One **cell** is 60 ticks.

| Time | Min | Nominal | Max | Measured |
|---|---|---|---|---|
| Level of *n* cells, both directions | 60n − 6 | 60n | 60n + 6 | from one edge of `LINE` to the next edge, inside a message |
| End of message | 360 | – | – | `LINE` high without a break since a rising edge |
| Device's reply (TAKE, PASS, AGAIN) | 400 | 500 | 600 | last rising edge of the cartridge's message to first falling edge of the reply |
| Cartridge's answer | 400 | 700 | 1200 | last rising edge of the device's message to first falling edge of the answer |
| Device's ASK | – | – | 100,000 | call of `transact` to first falling edge of ASK |
| Silence: device gives up | 2000 | – | – | last rising edge of the device's message, with no falling edge since |
| Pause before the next ASK | 600 | – | – | last edge of the previous exchange to first falling edge of ASK; 2000 if that exchange ended in silence |

- The tolerance applies to each interval between neighbouring edges on its own. Deviations may therefore add up over a message.
- The device sends ASK once `transact` has been called for the exchange. The cartridge gives up waiting if ASK has not begun 100,000 ticks after that call. The pause before ASK, where one is still running, counts towards this time.
- A run has 9 exchanges and must be finished within 1,200,000 ticks, counted from the end of the device's setup and including the time between the calls of `transact`. The messages, the gaps between them and the shortest silences take less than 200,000 ticks of this in total.
- `transact` returns when the exchange is over on the wire. The device never pulls `LINE` low outside its own messages.

## 3. Coding and frame

All data is a row of nibbles (4 bits). Each nibble is sent as a **quad** of five cells. With bit 0 the lowest bit of the nibble, the cells are, in time order:

`bit 0, bit 1, hinge, bit 2, bit 3`

A cell is high for 1 and low for 0. The **hinge** is always the inverse of the cell just before it (bit 1). Fields longer than one nibble are sent **highest nibble first**.

A message consists of, in this order and without gaps:

1. **Start mark**: low for 7 cells if the device sends, low for 8 cells if the cartridge sends; then high for 1 cell.
2. The quads of the message, the last three being the check field.
3. **Closing mark**: high for 1 cell, low for 1 cell, then `LINE` is let go. This rising edge is the last edge of the message.

Neighbouring cells of equal level join into one longer level. After the start mark no level inside a message is longer than 5 cells. A message is therefore over when `LINE` has been high for 360 ticks. This also holds for damaged messages: they begin with a low level (of 7 to 9 cells), every level in them is a whole number of cells within the tolerance of section 2, no level after the first is longer than 5 cells, and they end with a rising edge, after which `LINE` stays high. Their start mark, number of cells and closing mark may be wrong. No message of the cartridge has more than 18 quads.

## 4. Messages

Numbers in brackets are the nibbles of each field. Fields are sent in the order shown.

| Message | Sender | Fields | Quads |
|---|---|---|---|
| ASK | device | type = 0x9 [1], tag [1], item [2], want [3], least [3], check [3] | 13 |
| OFFER | cartridge | type = 0x6 [1], tag [1], grant [3], stock [3], token [4], check [3] | 15 |
| REFUSE | cartridge | type = 0xA [1], tag [1], reason [1], check [3] | 6 |
| TAKE | device | type = 0x3 [1], tag [1], amount [3], receipt [4], check [3] | 12 |
| PASS | device | type = 0xC [1], tag [1], short [3], check [3] | 8 |
| AGAIN | device | type = 0x5 [1], tag [1], count [1], check [3] | 6 |

- **tag**, **item**, **want**, **least** come from the exchange dict. The device puts the tag of the exchange into all its messages.
- **grant**: the amount the cartridge can give, 0 to 4095. It may be larger than want.
- **stock**: the content of the cartridge, 0 to 4095. **token**: any 16-bit number. **reason**: 0 to 15.
- **amount** = the smaller of want and grant.
- **receipt** = (token + amount) mod 65536.
- **short** = least − grant.
- **count** = 1 in the first AGAIN of an exchange, 2 in the second.

## 5. Check field

The check is a 12-bit cyclic code with polynomial x^12 + x^11 + x^8 + x^7 + x^6 + x^4 + x + 1 (0x9D3 without the top term) and start value 0x6B5. It covers all nibbles from type up to the last one before the check field, bit by bit **in the order in which they are on the wire** (bit 0 of each nibble first). Marks and hinges are not covered. For each bit:

1. x = (bit 11 of the register) XOR (the data bit).
2. Shift the register left by one and keep 12 bits.
3. If x is 1, XOR the register with 0x9D3.

The final register is the check field, with no further change. It is sent like any 3-nibble field: highest nibble first, and in each nibble bit 0 first.

**Example.** AGAIN with tag 2 and count 1 has the nibbles 5, 2, 1. The register starts at 0x6B5. The four bits of nibble 5 (1, 0, 1, 0) take it to 0x4B9, 0x972, 0x2E4, 0x5C8. It is 0x553 after nibble 2 and 0x27B after nibble 1. The check is 0x27B, so the quads sent are 5, 2, 1, 2, 7, B. On the wire, in cells (L low, H high):

`L7 H2 L1 H2 L2 H1 L3 H1 L1 H1 L3 H1 L3 H2 L1 H1 L1 H2 L2 H2 L1`, then let go.

## 6. The exchange

The device sends ASK and waits for the answer. After each answer it judges it in this order:

1. **Damaged**, if at least one of these is true:
   - the start mark is not 8 cells low;
   - the last two cells before the final rising edge are not one high and one low (wrong closing mark);
   - the cells between the high cell of the start mark and those last two cells are not a whole number of quads;
   - a hinge is not the inverse of the cell before it;
   - the check field is wrong;
   - the type is neither OFFER nor REFUSE;
   - the number of quads is not the one in section 4 for that type.

   If the device has sent fewer than two AGAINs in this exchange, it sends AGAIN and waits for the next answer, which is judged in the same way. If it has already sent two, it sends nothing and the exchange ends with `"damaged"`.
2. **Stale**: a sound OFFER or a sound REFUSE whose tag is not the tag of this exchange. The device sends nothing; the exchange ends with `"stale"`.
3. **REFUSE**: the device sends nothing; the exchange ends with `"refused"`.
4. **OFFER with grant ≥ least**: the device sends TAKE; the exchange ends with `"taken"`.
5. **OFFER with grant < least**: the device sends PASS; the exchange ends with `"passed"`.

If no answer begins within 2000 ticks after ASK or after an AGAIN, the device sends nothing more and the exchange ends with `"silent"`. The cartridge never answers TAKE or PASS.

## 7. Values

**Exchange dict** (all int): `tag` 0 to 15; `item` 0 to 255; `want` 20 to 4000; `least` 2 to want − 1.

**Return value of `transact`**: a dict with exactly these six keys.

| `result` (str) | `amount` | `stock` | `token` | `reason` | `again` |
|---|---|---|---|---|---|
| `"taken"` | amount sent in TAKE | from OFFER | from OFFER | None | n |
| `"passed"` | 0 | from OFFER | from OFFER | None | n |
| `"refused"` | None | None | None | from REFUSE | n |
| `"stale"` | None | None | None | None | n |
| `"damaged"` | None | None | None | None | 2 |
| `"silent"` | None | None | None | None | n |

All values other than `result` and None are ints. n is the number of AGAINs sent in this exchange, 0 to 2. `token` is the token itself, not the receipt.

## 8. A complete exchange

Exchange dict: `{"tag": 2, "item": 76, "want": 300, "least": 200}`

| Step | Sender | Message | Quads (hex) |
|---|---|---|---|
| 1 | device | ASK: item 0x4C, want 0x12C, least 0x0C8, check 0xDC4 | 9 2 4 C 1 2 C 0 C 8 D C 4 |
| 2 | cartridge, 400 to 1200 ticks later | an answer whose check field is wrong | – |
| 3 | device, 400 to 600 ticks later | AGAIN: count 1, check 0x27B | 5 2 1 2 7 B |
| 4 | cartridge, 400 to 1200 ticks later | OFFER: grant 250 (0x0FA), stock 1000 (0x3E8), token 0x7B1E, check 0xC82 | 6 2 0 F A 3 E 8 7 B 1 E C 8 2 |
| 5 | device, 400 to 600 ticks later | TAKE: amount 250 (0x0FA), receipt 0x7C18, check 0x2BD | 3 2 0 F A 7 C 1 8 2 B D |

Returned: `{"result": "taken", "amount": 250, "stock": 1000, "token": 31518, "reason": None, "again": 1}`
