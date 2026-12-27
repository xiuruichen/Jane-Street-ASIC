# QUINTRA: the bay-to-pack charging agreement link

**Purpose.** A charging bay and a removable battery pack agree on a charging current before power is switched on. The bay asks, the pack makes an offer or refuses, and the bay takes the offer or passes on it. Contacts are dirty and bounce, so both sides can recognise a damaged message and ask for it once more.

**You build the bay ("the device").** The peer is the pack. All times are in ticks (60 ticks = 1 microsecond). Hexadecimal numbers are written 0x...

## 1. Wires

| Name | Kind | Driven by | Idle level |
|---|---|---|---|
| `U0` `U1` `U2` `U3` `U4` | out | bay, always | 0 |
| `D0` `D1` `D2` `D3` `D4` | in | pack, always | 0 |
| `TIE` | od (pull-up) | both; each side only pulls it low or lets it go | 1 (nobody pulls) |

The bay talks on the lanes U0..U4, the pack on D0..D4. `TIE` is low while somebody is talking. There is no clock and no ready wire. Once the bay's setup is over, its lanes are 0 and it does not pull `TIE`, except as described below.

## 2. Symbols

One symbol carries one nibble (0..15). A symbol is a **change**: at least three of the talker's five lanes toggle together, and the others stay. Which lanes toggle gives the nibble; the levels themselves mean nothing. In the toggle mask, bit 0 (value 1) is lane 0 and bit 4 (value 16) is lane 4.

| nibble | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | A | B | C | D | E | F |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| mask (decimal) | 7 | 11 | 13 | 14 | 15 | 19 | 21 | 22 | 23 | 25 | 26 | 27 | 28 | 29 | 30 | 31 |

A change of only one or two lanes is not a symbol; it is a sign of damage.

## 3. Messages and flinches

**Message:** the talker pulls `TIE` low with its lanes at 0, sends its symbols, lets `TIE` go, and then returns all its lanes to 0 (the *relax*). The relax happens while `TIE` is high and is not a symbol.

**Flinch:** `TIE` is pulled low and let go again with no lane changing in between. It means "your last message reached me damaged, send it again".

These times hold for both sides, for whatever each side sends:

| Time | min | nominal | max | measured |
|---|---|---|---|---|
| lead | 60 | 90 | 120 | `TIE` falls → first edge of the first symbol |
| symbol | 64 | 80 | 96 | first edge of a symbol → first edge of the next symbol |
| skew | 0 | 2 | 6 | first edge of a symbol → last edge of the same symbol |
| tail | 60 | 90 | 120 | first edge of the last symbol → `TIE` rises |
| relax | 20 | 50 | 80 | `TIE` rises → each lane that is still 1 falls to 0 |
| flinch | 160 | 200 | 240 | `TIE` falls → `TIE` rises, for a flinch |

Every lane changes at most once in a symbol and once in the relax. The bay's lanes do not change at any other time.

These times belong to the exchange:

| Time | min | nominal | max | measured |
|---|---|---|---|---|
| bay's reaction | 120 | 330 | 540 | `TIE` rises at the end of the pack's message or flinch → `TIE` falls by the bay |
| pack's answer | 200 | 600 | 1500 | `TIE` rises at the end of the bay's ASK or flinch → `TIE` falls by the pack |
| bay's patience | 2400 | 3000 | 20,000 | `TIE` rises at the end of the bay's ASK (first or repeated) or flinch, no answer comes → the bay gives up |
| pause | 400 | 450 | see below | last rise of `TIE` in an exchange → `TIE` falls for the ASK of the next exchange. After an unanswered ASK or flinch this pause is at least 2400 |

The bay starts an exchange at any time after `transact` was called for it, within two limits:

- The pack gives up if the ASK does not begin within 200,000 ticks after `transact` was called.
- The whole run of 12 exchanges must be finished within 1,190,000 ticks after the end of the bay's setup. This includes every pause, every patience and the time the user takes between exchanges.

Without patience and pauses, an exchange takes less than 20,000 ticks from its first fall to its last rise of `TIE`. The run limit therefore leaves on average about 79,000 ticks per exchange for patience, pause and user together. The 200,000 ticks allow a single slow start, not a slow start of every exchange.

The bay never pulls `TIE` while the pack is pulling it, nor while the pack's answer is due.

## 4. Frame layout

A message is a list of fields followed by the check. A field of more than one nibble is sent **low nibble first**. The number in brackets is the number of nibbles.

| Message | From | Fields in the order of sending | Symbols with check |
|---|---|---|---|
| ASK | bay | kind = 1 (1), try (1), bay (2), ticket (4), want (3) | 15 |
| OFFER | pack | kind = 6 (1), charge (2), ticket (4), volts (4), limit (3), temp (2), seal (4) | 24 |
| REFUSE | pack | kind = 9 (1), reason (1), ticket (4), wait (3) | 13 |
| TAKE | bay | kind = 0xC (1), seal (4), grant (3) | 12 |
| PASS | bay | kind = 0xA (1), seal (4), why (1) | 10 |

- **try**: 0 in the first ASK of an exchange, 1 in the repeated one.
- **bay**, **ticket**, **want**: from the exchange dict. want, limit and grant are in units of 10 mA.
- **charge**: 0..100 percent. **volts**: 0..65535 mV. **limit**: 0..4095. **temp**: degrees Celsius, 8 bits, two's complement, -128..127.
- **seal**: 16 bits chosen by the pack. The bay sends it back in TAKE or PASS.
- **reason**: 0..15. **wait**: 0..4095 seconds.
- **grant**: the smaller of want and limit.
- **why**: the sum of all that apply: 1 if volts > vmax; 2 if limit < need; 4 if temp < 0 or temp > 45.

## 5. Check

The check has two 8-bit registers, P and Q. For messages of the bay they start at P = 0x5A, Q = 0x3C; for messages of the pack at P = 0xA5, Q = 0x3C. For every nibble n of the fields, in the order of sending, do these two steps in this order:

1. P = (rotl3(P XOR Q) + n) mod 256
2. Q = (5 * Q + P) mod 256, with the new P

rotl3 rotates 8 bits to the left by 3 places (0x66 becomes 0x33). The check is then sent as four nibbles: low nibble of P, high nibble of P, low nibble of Q, high nibble of Q.

**Example**, an ASK with try 0, bay 0x12, ticket 0x4B07, want 200 (0x0C8):

| n | 1 | 0 | 2 | 1 | 7 | 0 | B | 4 | 8 | C | 0 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| P after | 34 | A2 | 03 | 75 | 21 | 70 | 64 | 7E | 61 | 67 | F7 |
| Q after | 60 | 82 | 8D | 36 | 2F | 5B | 2B | 55 | 0A | 99 | F4 |

(P and Q in hexadecimal.) The check nibbles are 7, F, 4, F.

## 6. The exchange

The bay sends ASK with try = 0 and waits for the pack. What it does next depends on what comes:

1. **Nothing** (`TIE` does not fall): the bay gives up after its patience and sends nothing more. Status `"silent"`. The same holds if nothing comes after the repeated ASK or after the bay's flinch; `asks` and `bad` then still count what happened before.
2. **A flinch:** if it answers the first ASK, the bay sends the ASK again with try = 1, within its reaction time, and waits again. If it answers the second ASK, the bay sends nothing more. Status `"unheard"`.
3. **A damaged message:** if it is the first damaged one of this exchange, the bay sends a flinch within its reaction time and waits; the pack then sends its answer again. If it is the second damaged one, the bay sends nothing more. Status `"damaged"`.
4. **An undamaged message, OFFER or REFUSE, whose ticket is not the ticket of this exchange:** the bay sends nothing more. Status `"stray"`.
5. **REFUSE with the right ticket:** the bay sends nothing more. Status `"refused"`.
6. **OFFER with the right ticket:** the bay works out *why*. If it is 0, the bay sends TAKE, status `"granted"`. Otherwise it sends PASS, status `"passed"`. Either is sent within the reaction time. The pack never answers TAKE or PASS, and the exchange is over.

A message of the pack is **damaged** if at least one of these is true:

- one of its changes toggles fewer than three lanes;
- its first nibble is neither 6 nor 9;
- its number of symbols is not the number that belongs to its first nibble (24 or 13);
- its check is wrong.

The end of the pack's message is always the rise of `TIE`, however many symbols came. Timing alone never makes a message damaged. The pack keeps to the times of section 3 in damaged messages too, counting a change of one or two lanes like a symbol. It sends at least 1 and at most 32 changes in a message. It flinches only in answer to an ASK. A repeated ASK and damaged messages can occur in the same exchange; they are counted separately.

## 7. What the user hands over and gets back

Exchange dict (all plain int):

| key | range | meaning |
|---|---|---|
| `bay` | 0..255 | number of the bay |
| `ticket` | 0..65535 | number of this exchange |
| `want` | 1..4095 | wanted current, 10 mA |
| `need` | 1..want | lowest useful current, 10 mA; never sent |
| `vmax` | 0..65535 | highest voltage of the bay, mV; never sent |

A run has 12 exchanges. `transact` returns after the exchange is over on the wires. It returns a dict that always has exactly these 11 keys:

| key | value |
|---|---|
| `status` | `"granted"`, `"passed"`, `"refused"`, `"stray"`, `"damaged"`, `"unheard"` or `"silent"` |
| `asks` | how many ASKs were sent: 1 or 2 |
| `bad` | how many damaged messages were received: 0, 1 or 2 |
| `charge`, `volts`, `limit`, `temp` | int from the OFFER (temp signed) if status is granted or passed, otherwise None |
| `grant` | int as sent in TAKE if granted, otherwise None |
| `why` | int as sent in PASS if passed, otherwise None |
| `reason`, `wait` | int from the REFUSE if refused, otherwise None |

A stray message gives None for all of its fields.

## 8. A complete exchange

Handed over: `{"bay": 18, "ticket": 19207, "want": 200, "need": 100, "vmax": 25200}` (ticket 0x4B07). The pack offers charge 57, volts 16800 (0x41A0), limit 150 (0x096), temp 23 (0x17), seal 0xD25E. All times are nominal, with skew left out.

| tick | event |
|---|---|
| 0 | bay pulls `TIE` low |
| 90, 170, ... 1210 | bay sends ASK: 1 0 2 1 7 0 B 4 8 C 0, check 7 F 4 F |
| 1300 | bay lets `TIE` go |
| 1350 | bay's lanes return to 0 |
| 1900 | pack pulls `TIE` low |
| 1990, 2070, ... 3830 | pack sends OFFER: 6 9 3 7 0 B 4 0 A 1 4 6 9 0 7 1 E 5 2 D, check 1 6 4 C (P = 0x61, Q = 0xC4) |
| 3920 | pack lets `TIE` go |
| 3970 | pack's lanes return to 0 |
| 4250 | bay pulls `TIE` low (volts, limit and temp are all in order: why = 0) |
| 4340, 4420, ... 5220 | bay sends TAKE: C E 5 2 D 6 9 0, check F A E C (P = 0xAF, Q = 0xCE) |
| 5310 | bay lets `TIE` go |
| 5360 | bay's lanes return to 0 |

The levels of U4..U0 during the ASK, read as a number with U0 as bit 0, are after each symbol: 11, 12, 1, 10, 28, 27, 0, 15, 24, 4, 3, 21, 10, 5, 26, and 0 after the relax.

Returned: `{"status": "granted", "asks": 1, "bad": 0, "charge": 57, "volts": 16800, "limit": 150, "temp": 23, "grant": 150, "why": None, "reason": None, "wait": None}`
