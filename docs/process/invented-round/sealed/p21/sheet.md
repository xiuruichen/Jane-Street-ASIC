# Stillwire: link between a dosing controller and a reagent cartridge

## 1. Purpose
A dosing machine has exchangeable reagent cartridges. The **controller** asks a cartridge for its state, draws liquid from it, sets its dose limit, tells all cartridges how much time has passed, and writes short notes to them. **You build the cartridge (the device).** The controller starts every exchange. There is no clock wire. Every symbol flips three or four of four wires at once, and the information is *which wire stayed still*.

## 2. Wires
| Name | Kind | Driven by | Idle level |
|---|---|---|---|
| `W0` `W1` `W2` `W3` | `bidir0` | controller and device in turn | 0 (nobody drives) |
| `RDY` | `out` | device, always | 0 |

One tick is 1/60 µs. From the end of its setup the device leaves `W0`..`W3` undriven except while it replies (section 6). A *state* is written as one hex digit with `W3` as the highest bit and `W0` as the lowest.

## 3. Symbols
A symbol is a change from one state to the next. There are five:

| Symbol | Wires that flip | XOR on the state |
|---|---|---|
| dibit 0 | all but `W0` | E |
| dibit 1 | all but `W1` | D |
| dibit 2 | all but `W2` | B |
| dibit 3 | all but `W3` | 7 |
| **mark** | all four | F |

The time of a symbol is the time of its **first** edge. Each flipping wire has exactly one edge per symbol.

## 4. Frame (both directions)
From rest (state 0): **opening mark** (state becomes F), the message bytes, the 12-bit check field, **closing mark**. There is no length field: the closing mark ends the message.

- Bytes are sent in the order given below. Each byte is 4 dibits, **least significant dibit first** (bits 1:0, then 3:2, 5:4, 7:6).
- 16-bit numbers are sent **low byte first**.
- The check field is 6 dibits, least significant dibit first (bits 1:0 first, 11:10 last).
- After the closing mark the sender holds the state, then **folds**: it drives all wires that are still high to 0. Then it releases all four wires. A fold is not a symbol. If the state after the closing mark is already 0, the fold has no edges.

## 5. Check rule
Polynomial x^12 + x^11 + x^8 + x^7 + x^5 + x^2 + x + 1, least significant bit first. With a 12-bit register R, for each message byte in the order sent (marks are not included):

    R = R xor byte
    8 times: if R is odd: R = (R >> 1) xor 0xE59, else: R = R >> 1

The final R is the check field; nothing is inverted.

- **Command** (from the controller): R starts at **0x6C3**.
- **Reply** (from the device): R starts at the **check field of the command being answered**.

Example: command bytes 23 2C 01. R after each byte: DC9, 1E3, CAB. The check field is 0xCAB. Reply bytes A3 2C 01 BC 02, starting at CAB: 598, D5D, 50E, EF2, 6E9. The check field is 0x6E9.

## 6. Times (ticks)
C is the first edge of the command's closing mark. Q is the first edge of the reply's closing mark.

| Time | min | nom | max |
|---|---|---|---|
| **Controller** | | | |
| `RDY` high to first edge of the opening mark | 200 | 600 | 1500 |
| First edge of a symbol to first edge of the next (marks included) | 100 | 120 | 140 |
| First to last edge within one symbol | 0 | 2 | 6 |
| C to the fold (all wires at the same time) | 100 | 120 | 140 |
| C to release of all four wires | 160 | 200 | 240 |
| **Device** | | | |
| First edge of the command's opening mark to `RDY` low | 0 | 100 | 400 |
| C to the moment the device begins to drive a wire | 260 | 275 | (opening mark) |
| **C to the first edge of the reply's opening mark (deadline)** | 300 | 390 | **480** |
| First edge of a symbol to first edge of the next (marks included) | 96 | 120 | 144 |
| First to last edge within one symbol | 0 | 2 | 12 |
| Q to each falling edge of the fold | 96 | 120 | 144 |
| Q to release of each of the four wires | 160 | 200 | 260 |

If the device drives a wire before its opening mark, it drives it at 0. In each reply it takes each wire once and releases it once. Both sides must never drive a wire at the same time.

## 7. `RDY`
`RDY` is low after setup. It goes high only after `transact` was called for the next exchange and all values of that exchange are loaded. It stays high until the opening mark arrives, goes low within the time above, and stays low until the next exchange has been prepared in the same way. So it has exactly one high period per exchange. The 200 to 1500 ticks before the opening mark always count from the rising edge of `RDY`, also after an exchange without a reply. The controller waits for `RDY` as long as needed, but the whole run must fit in 1,100,000 ticks.

## 8. Values
**Exchange dict** (given to `transact` for each exchange):

| Key | Range | Meaning |
|---|---|---|
| `"slot"` | 0..14 | own slot number, the same in the whole run |
| `"stock"` | 0..65535 | liquid in the cartridge now |
| `"warmth"` | 0..255 | temperature reading now |

**Registers** that the device keeps from exchange to exchange: `limit` (16 bits, **500** after setup) and `age` (16 bits, **0** after setup). `stock` is not kept: each exchange uses the value in its own dict.

## 9. Messages
The first command byte is `kind * 16 + slot`. Slot 15 means all cartridges. Only TICK is sent to slot 15, and TICK is sent only to slot 15.

| Kind | Name | Bytes after the first | What the device does | Reply bytes |
|---|---|---|---|---|
| 1 | ASK | `pick` (1..15) | nothing | code, then the picked values in this order: bit 0 `stock` (2 bytes), bit 1 `warmth` (1), bit 2 `limit` (2), bit 3 `age` (2) |
| 2 | DRAW | `amount` (2 bytes, 0..65535) | `granted` = smallest of `amount`, `limit`, `stock` | code, `granted` (2), `stock - granted` (2) |
| 3 | TUNE | `new` (2 bytes, 1..65535) | `limit` = `new` | code, **old** `limit` (2) |
| 4 | TICK | `minutes` (2 bytes, 0..65535) | `age` = (`age` + `minutes`) mod 65536 | **no reply** |
| 5 | NOTE | 1 to 12 text bytes (0..255 each) | nothing | code, number of text bytes (1) |

The first reply byte, `code`, is `outcome * 16 + own slot`. The outcome is 10 (0xA) in every reply, except for DRAW:

- 10 (FULL) if `amount` <= `limit` and `amount` <= `stock`
- otherwise 11 (CAPPED) if `limit` <= `stock`
- otherwise 12 (DRAINED)

**A command for another slot** (0..14, not the device's own) is neither answered nor carried out: `limit` and `age` stay as they are. Replies of other cartridges never appear on these wires.

**Errors:** this protocol has no error handling. The controller sends only complete, legal messages with a correct check field and keeps all its times. The device need not verify anything, and no behaviour is defined for damaged messages.

## 10. Return value of `transact`
`transact` must not return before the exchange is over. With a reply, that is when the device has released all four wires. Without a reply (TICK, or a command for another slot), it is 260 ticks after C. There is no latest time for the return. It always returns a dict with exactly these keys:

| Case | `"kind"` | `"data"` | `"check"` |
|---|---|---|---|
| ASK | `"ASK"` | `pick` (int) | in all cases: the check field of the command (int) |
| DRAW | `"DRAW"` | `[amount, granted]` (list of int) | |
| TUNE | `"TUNE"` | `new` (int) | |
| TICK | `"TICK"` | `age` after the addition (int) | |
| NOTE | `"NOTE"` | the text bytes in the order received (list of int) | |
| any command for another slot | `"OTHER"` | `None` | |

## 11. A complete exchange
Dict `{"slot": 3, "stock": 1000, "warmth": 25}`, `limit` is 500. The controller draws 300.

1. `transact` is called, the device loads the values and raises `RDY`. 600 ticks later the opening mark arrives, and the device lowers `RDY`.
2. Command bytes 23 2C 01, check 0xCAB. Dibits: 3 0 2 0, 0 3 2 0, 1 0 0 0, check 3 2 2 2 0 3.
   States, one every 120 ticks: **F** 8 6 D 3 D A 1 F 2 C 2 C B 0 B 0 E 9 **6**. The last one is the closing mark, at time C.
3. At C + 120 the controller drives state 0, at C + 200 it releases the wires.
4. `granted` = 300, 700 remain, outcome FULL. Reply bytes A3 2C 01 BC 02, check 0x6E9.
   At C + 275 the device drives all four wires at 0. At C + 390 it sends its opening mark.
   States: **F** 8 6 D 6 8 F 4 A 7 9 7 9 7 0 7 C 7 9 7 9 4 F 4 3 8 5 **A**. The last one is at time Q.
5. At Q + 120 the device drives state 0, at Q + 200 it releases the wires.
6. `transact` returns `{"kind": "DRAW", "data": [300, 300], "check": 3243}`.
