# RONDEL: one-wire telemetry from a turning spindle

## 1. Purpose
A battery-powered sensor unit (the **rotor**) turns with the spindle of a machine tool. It reports speed, strain and temperature to a fixed **listener** through one optical coupler. There is no way back, and the rotor's supply may fail at any moment, so a message can stop anywhere or be started afresh. The listener is the device described here. It only listens and reports what it heard.

All times are in ticks (1 tick = 1/60 microsecond).

## 2. Wires

| Name | Kind | Driven by | Idle level | Use |
|---|---|---|---|---|
| `RIM` | in | rotor | 0 | coded messages |
| `RDY` | out | listener | 0 | 1 = ready for the next exchange |

One exchange is one call of `transact`. It holds one transmission of the rotor.

## 3. Coding
Information lies only in the **interval** between two neighbouring edges of `RIM`, whether the wire is high or low meanwhile.

| Interval | Min | Nominal | Max |
|---|---|---|---|
| A | 50 | 64 | 78 |
| B | 98 | 112 | 126 |
| C | 146 | 160 | 174 |
| bar | 280 | 300 | 320 |

A, B and C form a ring: A → B → C → A. Each data bit is one interval, chosen relative to the interval before it:

- bit **0**: one step forward (after A comes B, after B comes C, after C comes A);
- bit **1**: one step backward (after A comes C, after C comes B, after B comes A).

For the first bit after a bar, the interval before it counts as **B**. So a first bit 0 is sent as C and a first bit 1 as A.

Two equal letters in a row (also a B directly after a bar) are never a bit. This is a **slip**, caused by a disturbance.

The rotor sends no other interval within a message. A transmission always begins with a rising edge followed by a bar, and a bar is always high.

## 4. Message
After the bar come, without any gap:

| Part | Size | Content |
|---|---|---|
| byte 0 | 8 bits | bits 0–4: rotor number 0–31; bits 5–7: kind |
| byte 1 | 8 bits | bits 0–3: `n`, number of body bytes, 0–15; bits 4–7: sequence number 0–15 |
| body | `n` bytes | depends on the kind |
| check | 16 bits | section 5 |

Bytes 0, 1 and the body are sent **bit 0 first**. The check is sent **bit 15 first**. A message has 8·(n+4) bits. It is complete at the edge that ends its last bit. This is a falling edge, after which `RIM` stays low.

| Kind | Name | `n` | Body, and `values` handed over |
|---|---|---|---|
| 1 | `BEAT` | 2 | speed, unsigned 16 bits: `[speed]` |
| 2 | `STRAIN` | 2, 4, 6, 8, 10 or 12 | n/2 samples, each signed 16 bits: `[s1, s2, ...]` in the order sent |
| 3 | `HEAT` | 3 | sensor (1 byte, unsigned), then temperature (signed 16 bits): `[sensor, temperature]` |
| 4 | `LAST` | 0 | the rotor is going to sleep: `[]` |

All 16-bit numbers in the body are sent **low byte first**. Signed numbers are two's complement (-32768 to 32767).

Every other kind (0, 5, 6, 7), and a kind from the table with an `n` that is not listed for it, is a **strange** message.

## 5. Check
A 16-bit cyclic code over bytes 0, 1 and the body, taken bit by bit in the order in which they are sent. The bar is not included. Polynomial 0x755B (x^16 is implied), start value 0xC3A5, no final inversion. For each bit b:

1. f = (bit 15 of R) xor b
2. R = (R shifted left by 1), cut to 16 bits
3. if f = 1: R = R xor 0x755B

After the last bit of the body (or of byte 1 if n = 0), R is the check.

**Example:** bytes 0x85, 0x90. Bits in sending order: `10100001 00001001`. R starts at C3A5 and becomes, after each bit:
874A, 7BCF, 82C5, 70D1, E1A2, B61F, 1965, 4791 (end of byte 0),
8F22, 6B1F, D63E, D927, B24E, 11C7, 238E, 3247.
The check is **0x3247**, sent as `00110010 01000111`.

## 6. What can happen in a transmission
The listener follows the edges in order. The **first** of these events decides the result:

- **Complete:** 8·(n+4) bits have arrived since the latest bar, with `n` taken from byte 1 as received. The status is then the first that applies:
  1. `"check"`: the received check is not the computed one;
  2. `"foreign"`: the rotor number differs from `rotor` in the exchange dict;
  3. `"strange"`: a strange message (section 4);
  4. `"ok"`: otherwise.
- **Slip:** an interval has the same letter as the one before it. Status `"slip"`. The rotor does not notice and goes on to the end of its message.
- **Cut:** the rotor stops and `RIM` has no edge for more than 500 ticks. Status `"cut"`. This may happen at either level and after any number of bits, even during the first bar. The unfinished interval is not a bit.

**Restart** decides nothing: if a bar comes in place of a bit, the rotor has given up the message and begins a new one with this bar. Everything received before it is dropped, and the bits are counted from zero again. There may be 0 to 3 restarts in one exchange, and a restarted message can meet any of the events above.

After the deciding event, all further edges of the exchange are ignored. In particular, if the rotor stops while `RIM` is high, `RIM` falls 800 to 1600 ticks (nominal 1200) after its last edge. This edge belongs to no message.

**End of the exchange:** the exchange is over when the deciding event has occurred and `RIM` has then been low without a break for at least 500 ticks since its last falling edge.

The listener must work normally in the next exchange, whatever happened in this one.

## 7. `RDY` and the course of an exchange

| Time | From | To | Min | Nominal | Max |
|---|---|---|---|---|---|
| preparation | call of `transact` | `RDY` rises | 0 | any | 200,000 |
| start | `RDY` rises | first rising edge of `RIM` | 200 | 800 | 3000 |
| busy | first rising edge of `RIM` | `RDY` falls | 0 | 100 | 400 |
| quiet | last falling edge of `RIM` | `transact` returns | 500 | 600 | no limit of its own |

- `RDY` is low from the end of the setup. It rises once per exchange, only after `transact` was called for that exchange, and only when the listener can receive at once.
- `RDY` stays high until the first rising edge of `RIM`. After it has fallen, it stays low until the next exchange is prepared. After the last exchange it stays low.
- The rotor sends only after `RDY` has risen. It gives up if `RDY` is not high 200,000 ticks after the call of `transact`.
- `transact` returns only when the exchange is over (section 6). There is no reply to the rotor and no deadline for one.
- A run has 12 exchanges, with any pauses between them, and must end within 1,100,000 ticks.

## 8. Exchange dict
One key: `"rotor"`, int, 0 to 31. It is the number of the rotor whose messages are wanted in this exchange. It can change from one exchange to the next.

## 9. Return value of `transact`
Always a dict with exactly these six keys:

| Key | Value |
|---|---|
| `"status"` | str: `"ok"`, `"check"`, `"foreign"`, `"strange"`, `"slip"` or `"cut"` |
| `"restarts"` | int: number of restarts before the deciding event (the first bar of the exchange is not a restart) |
| `"bytes"` | int: number of whole bytes (8 bits each) received since the latest bar, up to the deciding event. The two bytes of the check count too. A complete message gives n+4. The slipping interval is not a bit. |
| `"kind"` | str or None |
| `"seq"` | int or None |
| `"values"` | list of int, or None |

The last three depend on the status:

| Status | `kind` | `seq` | `values` |
|---|---|---|---|
| `"ok"` | `"BEAT"`, `"STRAIN"`, `"HEAT"` or `"LAST"` | sequence number | as in section 4 |
| `"strange"` | None | sequence number | the n body bytes in the order sent, each 0–255 (`[]` if n = 0) |
| `"check"`, `"foreign"`, `"slip"`, `"cut"` | None | None | None |

Example: a cut after one restart and 21 bits of the new message gives
`{"status": "cut", "restarts": 1, "bytes": 2, "kind": None, "seq": None, "values": None}`.

## 10. A complete exchange
`transact` is called with `{"rotor": 5}`. The listener prepares and raises `RDY`. Rotor 5 sends `LAST` (kind 4, n = 0) with sequence number 9: byte 0 = 5 + 4·32 = 0x85, byte 1 = 0 + 9·16 = 0x90, check 0x3247 (section 5).

800 ticks after `RDY` rose, `RIM` rises and stays high for a bar of 300. `RDY` falls 100 ticks after that rising edge. The 32 bits follow, the first one low, then high and low in turn:

| Part | Bits in sending order | Intervals |
|---|---|---|
| byte 0 | 1 0 1 0 0 0 0 1 | A B A B C A B A |
| byte 1 | 0 0 0 0 1 0 0 1 | B C A B A B C B |
| check, high half | 0 0 1 1 0 0 1 0 | C A C B C A C A |
| check, low half | 0 1 0 0 0 1 1 1 | B A B C A C B A |

With nominal times, these are 12 A, 11 B and 9 C, 3440 ticks in all. The last falling edge therefore comes 3740 ticks after the first rising edge. `RIM` stays low, and 600 ticks later `transact` returns

`{"status": "ok", "restarts": 0, "bytes": 4, "kind": "LAST", "seq": 9, "values": []}`.
