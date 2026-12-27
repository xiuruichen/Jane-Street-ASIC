# Dramline: drawing doses from a smart cartridge

## 1. Purpose

A dispenser (the **device**) draws liquid from an exchangeable cartridge (the **peer**), which keeps its own account of what is left. Before each dose the device asks for an amount. The cartridge grants it, offers less, or bars it. The device then takes or leaves the offer, and the cartridge confirms a taken dose with a receipt. Everything runs over one wire without a clock.

One tick is 1/60 microsecond. All times are in ticks. `0x` marks hexadecimal numbers.

## 2. Wires

| name | kind | driven by | idle level |
|---|---|---|---|
| `LINE` | `od` (shared, pull-up) | both sides in turn; each only pulls it low or lets it go | 1 (let go) |

There is no ready wire. From the end of its setup on, the device lets `LINE` go at all times except in the low runs of its own messages.

## 3. Coding: the step code

A message is a chain of **runs**. A run is the time between two neighbouring edges of `LINE`; low and high runs alternate. Each data run, low or high, carries two bits (a **dibit**, value 0 to 3).

A data run has one of five lengths, called its **class**:

| class | 0 | 1 | 2 | 3 | 4 |
|---|---|---|---|---|---|
| minimum | 52 | 92 | 132 | 172 | 212 |
| nominal | 60 | 100 | 140 | 180 | 220 |
| maximum | 68 | 108 | 148 | 188 | 228 |

The dibit is in the step from the class of the run before to the class of this run:

    class = (class of the run before + 1 + dibit) mod 5
    dibit = (class - class of the run before - 1) mod 5

So two neighbouring runs never have the same class. The steps go on through the whole message, across byte borders.

**Order.** Each byte is sent as four dibits, least significant dibit first (bits 1..0, then 3..2, 5..4, 7..6). Bit 1 of a byte is the upper bit of its first dibit, and so on. Fields of two bytes are sent low byte first.

## 4. Message

Both sides use the same layout:

| part | level | min | nominal | max | measured |
|---|---|---|---|---|---|
| opener | low | 300 | 320 | 340 | falling edge to rising edge |
| anchor | high | 52 | 60 | 68 | rising edge to falling edge |
| data runs | low, high, low, ... | see section 3 | | | edge to next edge |
| closer | low | 400 | 420 | 440 | falling edge to rising edge |

The anchor counts as a run of class 0: it is the "run before" of the first data run. The first data run is low. The number of data runs is a multiple of four, so the last one is high and ends with the falling edge of the closer. The message ends with the rising edge of the closer; `LINE` then stays high.

The data runs carry these bytes in this order: **head** (1 byte), **body** (0 to 15 bytes), **check** (2 bytes). The high four bits of the head are the kind of message, the low four bits are the number of body bytes.

| message | from | head | body |
|---|---|---|---|
| ASK | device | `0x15` | bay (1 byte), job (2), want (2) |
| GRANT | peer | `0x21` | lease (1) |
| PART | peer | `0x33` | lease (1), offer (2) |
| BARRED | peer | `0x41` | reason (1) |
| TAKE | device | `0x53` | lease (1), amount (2) |
| LEAVE | device | `0x61` | lease (1) |
| RECEIPT | peer | `0x74` | left (2), serial (2) |

All fields are unsigned. lease and reason are 0 to 255, left and serial are 0 to 65535, offer is 0 to want - 1.

## 5. Check

The check uses two 8-bit registers, `p` and `q`. **At the start of each exchange**, before the ASK, `p = 0x5A` and `q = 0xC3`. For every head and body byte `x`, in the order sent:

    p = rotate_left_8bit((p + x) mod 256, 3)
    q = ((q XOR p) * 5 + 1) mod 256          (with the new p)

The two check bytes are `p`, then `q`, as they stand after the last body byte. The check bytes themselves are not put through the registers.

The registers are **not** reset between the messages of an exchange. They run on through all its messages, from both sides, in the order in which they are on the wire. The check of a TAKE or LEAVE thus also covers the ASK and the GRANT or PART before it.

Example, an ASK with bay 12, job 4660 (`0x1234`), want 300 (`0x012C`):

| x | start | 15 | 0C | 34 | 12 | 2C | 01 |
|---|---|---|---|---|---|---|---|
| p | 5A | 7B | 3C | 83 | AC | C6 | 3E |
| q | C3 | 99 | 3A | 9E | FB | 32 | 3D |

Check bytes: `3E 3D`.

## 6. The exchange

1. The device sends an **ASK**, with bay, job and want from the exchange dict. Its first falling edge may come at any time up to 100,000 ticks after the call of `transact`; after that the peer gives up. There is no minimum.
2. The peer answers with exactly one of GRANT, PART or BARRED.
3. What the device does next depends on the answer:

| answer | the device |
|---|---|
| GRANT | sends TAKE with the received lease and amount = want |
| PART with offer >= least | sends TAKE with the received lease and amount = offer |
| PART with offer < least | sends LEAVE with the received lease |
| BARRED | sends nothing; the exchange is over |

4. After a TAKE the peer sends a RECEIPT. The device does not answer it; the exchange is over.
5. After a LEAVE the peer sends nothing; the exchange is over at the end of the LEAVE.

| time | min | nominal | max | measured |
|---|---|---|---|---|
| device's reaction (TAKE or LEAVE) | 80 | 240 | 480 | rising edge that ends the GRANT or PART, to the falling edge of the device's opener |
| peer's answer (any message) | 100 | 300 | 900 | rising edge that ends the device's message, to the falling edge of the peer's opener |

Any pause between exchanges is allowed, as long as a whole run of 8 exchanges, pauses included, ends within 1,200,000 ticks. Eight exchanges that use the maximum of every time on this sheet, the 100,000 ticks before each ASK included, take less than 1,000,000 ticks together, not counting the pauses between the end of one exchange and the next call of `transact`. Between the end of one exchange and the call of `transact` for the next one, the device leaves `LINE` alone.

**Errors.** Dramline has no error handling. The peer always answers, keeps its times, and sends only the messages above, with right check bytes, at the places above. The device need not verify the received check, and no behaviour is defined for anything else.

## 7. What the user hands over and gets back

The exchange dict has exactly these keys, all plain int:

| key | range | meaning |
|---|---|---|
| `"bay"` | 0 to 255 | bay in which the cartridge sits |
| `"job"` | 0 to 65535 | number of the job |
| `"want"` | 3 to 65535 | amount wanted |
| `"least"` | 2 to want - 1 | smallest amount that is still of use; never sent |

`transact` returns, after the exchange is over, a dict with exactly the keys shown. All numbers are plain int.

| case | return value |
|---|---|
| GRANT | `{"result": "full", "amount": want, "left": left, "serial": serial}` |
| PART, taken | `{"result": "part", "amount": offer, "left": left, "serial": serial}` |
| PART, left | `{"result": "declined", "offer": offer}` |
| BARRED | `{"result": "barred", "reason": reason}` |

`left` and `serial` come from the RECEIPT.

## 8. A complete exchange

Dict: `{"bay": 12, "job": 4660, "want": 300, "least": 200}`. All bytes are hexadecimal.

| from | message | bytes (head, body, check) |
|---|---|---|
| device | ASK | `15 0C 34 12 2C 01 3E 3D` |
| peer | PART, lease `0x9A`, offer 250 | `33 9A FA 00 C8 54` |
| device | TAKE, lease `0x9A`, amount 250 (250 >= 200) | `53 9A FA 00 63 48` |
| peer | RECEIPT, left 1750, serial 263 | `74 D6 06 07 01 1F F7` |

Returned: `{"result": "part", "amount": 250, "left": 1750, "serial": 263}`.

The ASK begins on the wire like this (nominal times):

| run | opener | anchor | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 |
|---|---|---|---|---|---|---|---|---|---|---|
| level | low | high | low | high | low | high | low | high | low | high |
| byte | | | 15 | 15 | 15 | 15 | 0C | 0C | 0C | 0C |
| dibit | | | 1 | 1 | 1 | 0 | 0 | 3 | 0 | 0 |
| class | | 0 | 2 | 4 | 1 | 2 | 3 | 2 | 3 | 4 |
| ticks | 320 | 60 | 140 | 220 | 100 | 140 | 180 | 140 | 180 | 220 |
