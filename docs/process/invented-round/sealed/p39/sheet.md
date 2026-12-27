# Maypole: one-way telemetry from a rotor

## Purpose
A measuring head on a turning shaft sends strain readings, revolution counts and labels to a fixed hub over five sliding contacts. Exactly two of the five contacts are high in every settled state, so the head draws a constant current. There is no clock wire: each symbol is a change of state. The **peer** is the rotor head (it only sends). The **device** is the hub: it listens and hands over what it received.

One tick is 1/60 µs. All times are in ticks.

## Wires
| Name | Kind | Driven by | Level at rest |
|---|---|---|---|
| A, B | in | peer | 1 before the first message, later see "Rest" |
| C, D, E | in | peer | 0 before the first message, later see "Rest" |
| READY | out | device | 0 |

## States and steps
A settled state has exactly two wires high. The states are numbered:

| State | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 |
|---|---|---|---|---|---|---|---|---|---|---|
| Wires that are high | A B | C D | A E | B C | D E | A C | B D | C E | A D | B E |

A **step** is the change from one state to a different one. Its size is (new state − old state) mod 10, which is 1 to 9.

- Size 1 to 8 carries a **digit** of three bits: digit = size − 1 (0 to 7).
- Size 9 is the **marker**, written M.

In one step two or four wires change, each exactly once, in any order and not necessarily together. While they change, the wires can show any pattern, including one that looks like another state. Only the settled state after the step counts.

**Rest.** After a message the wires stay in the last state reached. The first step of the next message starts from there. Before the first message the state is 0.

## Times
| Time | Measured | Min | Nominal | Max |
|---|---|---|---|---|
| Step spacing | first edge of a step to first edge of the next step of the same message | 64 | 80 | 120 |
| Skew | first edge of a step to any other edge of the same step | 0 | 4 | 8 |
| Lead | READY rising to first edge of the message | 200 | 600 | 2000 |
| READY low | first edge of the message to READY falling | 0 | – | 300 |
| READY high | call of `transact` to READY rising | 0 | – | 50,000 |

The peer keeps the first three, the device the last two.

A run has 11 exchanges and must be over within 900,000 ticks, counted from the end of the device's setup. Even if READY takes the full 50,000 ticks every time (550,000 together) and every lead and message has its greatest length (less than 80,000 together), 270,000 ticks remain for the time between the end of a message and the next call of `transact`, all such pauses together.

## Message
All digits are sent in the order written here:

    M  row 0  row 1 ... row n  M  F0  F1        (n = 0 to 7)

Each **row** is five digits: d0 d1 d2 d3 g. The digits d0 to d3 form a 12-bit word, most significant digit first, and the most significant bit of a digit has the weight 4:
word = 512·d0 + 64·d1 + 8·d2 + d3. The digit g is the guard of the row.

The number of rows is not sent. After a guard comes either the first digit of another row or the marker that ends the rows. Markers occur only in the two places shown. The message is over with the step of F1.

### Row 0, the head
| Bits of the word | 11..9 | 8..5 | 4..0 |
|---|---|---|---|
| Field | kind | station, 0 to 14 | serial, 0 to 31 |

The serial goes up by one, modulo 32, with every message of the rotor, whatever its station. It starts anywhere. The device does not check it.

### Rows 1 to n, the data
| Kind | Name | n | Contents | `data` handed over |
|---|---|---|---|---|
| 0 | PULSE | 0 | none, sign of life | None |
| 1 | STRAIN | 1 to 7 | each word is one reading in two's complement, −2048 to 2047 | list of n int, in order of arrival |
| 2 | SPIN | 3 | row 1: upper 12 bits of the revolution count; row 2: its lower 12 bits; row 3: speed, unsigned | list of 2 int: [4096·word1 + word2, word3] |
| 3 | LABEL | 1 to 7 | two characters per word, the first in bits 11..6, the second in bits 5..0; character = ASCII code 32 + value (0 to 63) | str of 2n characters, spaces kept |

Kinds 4 to 7 are never sent, and the number of rows always fits the kind.

## Check rule
All check bits are parity bits. "^" is exclusive or, bit by bit.

**Guard.** Let L(x) rotate a digit left by one place: bit 2 → bit 0, bit 1 → bit 2, bit 0 → bit 1 (so L(1)=2, L(2)=4, L(4)=1, L(6)=5). For row r (0 to 7):

    g = d0 ^ L(d1) ^ L(L(d2)) ^ d3 ^ r

**Foot.** Over all rows, row 0 included and guards not included:

    F0 = exclusive or of all d0 and all d1
    F1 = exclusive or of all d2 and all d3

**Example.** STRAIN, station 5, serial 19, readings −3 and 1000:

| Row | Word | d0 d1 d2 d3 | Guard |
|---|---|---|---|
| 0 | 691 | 1 2 6 3 | 1 ^ 4 ^ 3 ^ 3 ^ 0 = 5 |
| 1 | 4093 | 7 7 7 5 | 7 ^ 7 ^ 7 ^ 5 ^ 1 = 3 |
| 2 | 1000 | 1 7 5 0 | 1 ^ 7 ^ 6 ^ 0 ^ 2 = 2 |

F0 = 1^2 ^ 7^7 ^ 1^7 = 5. F1 = 6^3 ^ 7^5 ^ 5^0 = 2.

## Disturbed messages
Interference in the rotor can change the value of any digits in rows 1 to n, of any guard and of F0 and F1. The four digits d0 to d3 of row 0, the markers, the number of steps and all times are always right.

The device does nothing about a disturbed message: it does not discard, correct or answer it. It hands over the data exactly as received, and reports in `flaws` which check digits do not agree with the received digits:

- bit r (value 2^r, r = 0 to 7) is 1 if the received guard of row r differs from the guard computed from the received d0 to d3 of that row;
- bit 8 (value 256) is 1 if the received F0 differs from the computed one;
- bit 9 (value 512) is 1 if the received F1 differs from the computed one.

All other bits are 0. An undisturbed message has `flaws` = 0.

*Example:* if d1 of row 2 above arrives as 6 instead of 7, the second reading is 936, the computed guard of row 2 is 0 and the computed F0 is 4. So `flaws` = 4 + 256 = 260.

## Exchange
One exchange is one message. The exchange dict has one key:

| Key | Values | Meaning |
|---|---|---|
| `station` | 0 to 14 | listen to this station only |
| | 15 | listen to all stations |

**READY.** It is low from the end of the setup. For each exchange:

1. After `transact` is called for the exchange, and never before, the device raises READY once it is able to receive with the value of `station` loaded.
2. READY stays high until the message begins.
3. READY goes low at most 300 ticks after the first edge of the message, whatever the message contains.
4. It stays low until step 1 of the next exchange. After the last exchange it stays low.

READY has no other edges. The peer sends exactly one message each time READY is high, and none while READY is low.

**Return value.** `transact` returns after the last step of the message.

- If `station` is neither 15 nor the station in the head, the message is for somebody else: `transact` returns `None`, disturbed or not. That ends the exchange; the device does not wait for another message.
- Otherwise it returns a dict with exactly these keys:

| Key | Value |
|---|---|
| `kind` | int, 0 to 3 |
| `station` | int, 0 to 14, from the head |
| `serial` | int, 0 to 31, from the head |
| `data` | None, list of int or str, as in the table of kinds |
| `flaws` | int, 0 to 1023 |

## A complete exchange
`transact` is called with `{"station": 5}`. The wires rest in state 0 (A and B high). The device raises READY; 600 ticks later the first step begins. The message is the example above, undisturbed, 19 steps:

| Symbol | M | 1 | 2 | 6 | 3 | 5 | 7 | 7 | 7 | 5 | 3 | 1 | 7 | 5 | 0 | 2 | M | 5 | 2 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Size | 9 | 2 | 3 | 7 | 4 | 6 | 8 | 8 | 8 | 6 | 4 | 2 | 8 | 6 | 1 | 3 | 9 | 6 | 3 |
| New state | 9 | 1 | 4 | 1 | 5 | 1 | 9 | 7 | 5 | 1 | 5 | 7 | 5 | 1 | 2 | 5 | 4 | 0 | 3 |

At nominal spacing the last step begins 1440 ticks after the first. READY has gone low within 300 ticks of the first edge. The wires stay in state 3 (B and C high), from which the next message starts. `transact` returns

    {"kind": 1, "station": 5, "serial": 19, "data": [-3, 1000], "flaws": 0}

With `{"station": 6}` the same message would make it return `None`.
