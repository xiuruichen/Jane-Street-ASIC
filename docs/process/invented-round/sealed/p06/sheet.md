# RINGSTEP: one-way cue feed for stage hoists

## 1. Purpose
A stage desk (the **peer**) sends cues to a hoist unit (the **device**): travel to a height, dwell, a height profile, or halt. The device only listens and hands each cue to its user. Numbers have variable length and are sent as steps around a ring of four positions. The desk may be interrupted in the middle of a message; the device must notice this and be able to take the next message.

All times are in ticks (1 tick = 1/60 microsecond). All numbers are unsigned.

## 2. Wires

| Name | Kind | Driven by | Idle level | Use |
|---|---|---|---|---|
| `PACE` | in | peer | 0 | clock; each rising edge is one *pulse* |
| `P0` | in | peer | 0 | ring position, see 3 |
| `P1` | in | peer | 0 | ring position, see 3 |
| `READY` | out | device | 0 | 1 = device is ready for the next message |

## 3. Coding
**Position.** The levels of `P1` and `P0` at a rising edge of `PACE` give a position:

| Position | 0 | 1 | 2 | 3 |
|---|---|---|---|---|
| `P1 P0` | 0 0 | 0 1 | 1 1 | 1 0 |

**Step.** The step of a pulse is (position now - position at the previous pulse) mod 4. For the first pulse of every message the previous position is **0**, whatever happened before.

| Step | Meaning |
|---|---|
| 1 | digit 0 |
| 2 | digit 1 |
| 3 | digit 2 |
| 0 | *rest*: closes the current word |

**Word.** A word is a number in base 3: 1 to 10 digits, **least significant digit first**, then one rest. The peer sends no needless zero digits at the most significant end; the number 0 is the single digit 0. The largest word is 59048.

**Message.** A message is a kind word, then the other words of that kind (section 4), then **one more rest**. That second rest in a row, a word without digits, ends the message. The position runs on through the whole message and is not reset between words.

There is no check field. Falling edges of `PACE` carry no information.

## 4. Messages

| Kind | Name | Words after the kind word |
|---|---|---|
| 0 | TRAVEL | hoist, height (0..59048 mm), speed (1..2186 mm/s) |
| 1 | DWELL | hoist, time (0..19682, unit 10 ms) |
| 2 | PROFILE | hoist, n (1..6), then n heights (0..59048 each) |
| 3 | HALT | reason (0..26); it has no hoist word and is meant for every device |
| 4..26 | reserved | 0 to 6 words of any value (0..59048), without a hoist word |

`hoist` is 1..80 for one hoist, or 0 for all hoists. The peer never sends a complete message with a wrong number of words, a value outside these ranges, or a kind above 26. A message has at most 8 words after the kind word.

## 5. Times

| Time | Measured from ... to ... | Min | Nominal | Max |
|---|---|---|---|---|
| Start | `READY` rises, or (if later) the peer has put its wires back to idle, to first rising edge of `PACE` | 200 | 400 | 2000 |
| First position | `P0`/`P1` take the first position to first rising edge of `PACE` | 40 | 60 | 100 |
| High | `PACE` rise to `PACE` fall | 40 | 50 | 120 |
| Low | `PACE` fall to next `PACE` rise in a message | 40 | 50 | 120 |
| Breath | the same, but only after a rest that closes a word; the peer uses it instead of Low in some places | 450 | 500 | 550 |
| Hold | `PACE` rise to the change of `P0`/`P1` to the next position | 20 | 30 | 40 |
| Clear | last `PACE` fall of a complete message to `P0` and `P1` = 0 | 20 | 60 | 120 |
| Silence | last `PACE` rise to the moment when the device takes the message as cut | 800 | 1000 | no maximum of its own, see rules 6 and 7 in section 6 |
| Restore | last `PACE` rise of a cut message to all peer wires = 0 | 900 | 1100 | 1500 |
| `READY` off | first `PACE` rise of a message to `READY` fall | 0 | 20 | 200 |

`P0` and `P1` change at the same time, once at most between two pulses. They are therefore stable from 40 ticks before to 20 ticks after every rising edge of `PACE`. They may already have the next position when `PACE` falls.

## 6. Rules of the exchange
1. One exchange is one message, complete or cut. The device takes part in exchange k once `transact` is called for it.
2. `READY` is 0 from the end of the device's setup. The device sets it to 1 only after `transact` was called for the exchange and its values are loaded.
3. `READY` stays 1 until the first rising edge of `PACE` of the message. It goes to 0 within 200 ticks after this edge.
4. `READY` then stays 0 until `transact` is called for the next exchange. It has exactly one rise and one fall per exchange. After the last exchange it stays 0.
5. A **complete** message is over at the falling edge of `PACE` that follows its last rest. A **cut** message is over 800 ticks after its last rising edge of `PACE`. `READY` must not rise again, and `transact` must not return, before the exchange is over. Both limits apply to every exchange, the last one included.
6. The peer waits for `READY` = 1 for at most 100,000 ticks, counted from the end of the previous exchange as defined in rule 5 (for the first one, from the end of the setup). Then it gives up and the device has failed. The device may use this time in full before every exchange; there is no other limit for all exchanges together.
7. After the end of the last exchange, `transact` must return within 50,000 ticks.

**Cut messages.** The peer may stop after any pulse of a message except its last one, in messages of every kind, reserved kinds included, and for any hoist. `PACE` then stays where it is, at **1 or 0**, and `P0`/`P1` keep the last position. A message is cut when 800 ticks or more pass after a rising edge of `PACE` without another one, before the message has ended. All pulses up to the stop count. Later (Restore) the peer puts all its wires to 0. This can happen while `READY` is already 1 for the next exchange: the falling edge of `PACE` and the changes of `P0`/`P1` are then not part of any message, and `READY` stays 1.

## 7. Exchange dict and return value
The exchange dict has one key: `"hoist"`, int, 1..80, the number of this device during this exchange. It can differ from one exchange to the next.

`transact` returns a dict with exactly these three keys:

- `"status"`: str
- `"kind"`: int or None
- `"words"`: list of int, in the order received, never including the kind word

The first row that fits applies:

| Case | `status` | `kind` | `words` |
|---|---|---|---|
| message cut, whatever its kind (HALT and 4..26 included) and hoist | `"cut"` | the kind word if its closing rest was received, else None | all words after the kind word whose closing rest was received; an unclosed word is dropped; `[]` if there are none |
| kind 4..26 | `"unknown"` | the kind | all words after the kind word |
| kind 0, 1 or 2, and the hoist word is neither 0 nor the dict's `hoist` | `"other"` | the kind | `[]` |
| every other complete message | `"cue"` | the kind | all words after the kind word (including hoist, and n for PROFILE) |

A message that stops after the closing rest of its last word, but before the final rest, is cut; all its words are returned.

## 8. Worked exchange
The dict is `{"hoist": 5}`. The peer sends TRAVEL, hoist 5, height 1250, speed 40.

Digits, least significant first:
- 0 = `0`
- 5 = `2 1` (2 + 1x3)
- 1250 = `2 2 0 1 0 2 1` (2 + 2x3 + 0x9 + 1x27 + 0x81 + 2x243 + 1x729)
- 40 = `1 1 1 1` (1 + 3 + 9 + 27)

| Pulse | Step | Position | `P1 P0` | Meaning |
|---|---|---|---|---|
| 1 | 1 | 1 | 0 1 | digit 0 |
| 2 | 0 | 1 | 0 1 | rest: kind = 0 |
| 3 | 3 | 0 | 0 0 | digit 2 |
| 4 | 2 | 2 | 1 1 | digit 1 |
| 5 | 0 | 2 | 1 1 | rest: hoist = 5 |
| 6 | 3 | 1 | 0 1 | digit 2 |
| 7 | 3 | 0 | 0 0 | digit 2 |
| 8 | 1 | 1 | 0 1 | digit 0 |
| 9 | 2 | 3 | 1 0 | digit 1 |
| 10 | 1 | 0 | 0 0 | digit 0 |
| 11 | 3 | 3 | 1 0 | digit 2 |
| 12 | 2 | 1 | 0 1 | digit 1 |
| 13 | 0 | 1 | 0 1 | rest: height = 1250 |
| 14 | 2 | 3 | 1 0 | digit 1 |
| 15 | 2 | 1 | 0 1 | digit 1 |
| 16 | 2 | 3 | 1 0 | digit 1 |
| 17 | 2 | 1 | 0 1 | digit 1 |
| 18 | 0 | 1 | 0 1 | rest: speed = 40 |
| 19 | 0 | 1 | 0 1 | rest: end of message |

With nominal times: `READY` rises at 0. `P1 P0` become 0 1 at 340. `PACE` rises at 400 and falls at 450. `READY` falls at 420. Pulses 2 to 19 rise at 500, 600, ... 2200, and `P0`/`P1` move to each next position 30 ticks after the previous rise. `PACE` falls for the last time at 2250: the exchange is over. `P0`/`P1` go to 0 at 2310.

`transact` returns `{"status": "cue", "kind": 0, "words": [5, 1250, 40]}`.

Variations of the same message:
- With the dict `{"hoist": 6}` it returns `{"status": "other", "kind": 0, "words": []}`.
- If the peer stops after pulse 9, it returns `{"status": "cut", "kind": 0, "words": [5]}`.
- If the peer stops after pulse 18, it returns `{"status": "cut", "kind": 0, "words": [5, 1250, 40]}`.
- If the peer stops after pulse 2, 3 or 4, it returns `{"status": "cut", "kind": 0, "words": []}`.
- If the peer stops after pulse 1, it returns `{"status": "cut", "kind": None, "words": []}`.
