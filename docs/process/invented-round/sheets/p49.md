# SEPTAL: seven-way stepped parcel link

## 1. Purpose
A field logger (the **peer**) hands stored records, called *parcels*, to a reader (the **device**, which you build). The logger may be very slow or pause at any point, and so may the reader, so there is no clock and no bit rate. Every step is requested on one wire and acknowledged on another. Data flows only from the peer to the device.

One tick is 1/60 µs. All times are in ticks. Numbers starting with 0x are hexadecimal.

## 2. Wires

| Wire | Kind | Driven by | Idle level | Meaning |
|---|---|---|---|---|
| `ASK` | in | peer | 0 | every change, up or down, requests one step |
| `L0`, `L1`, `L2` | in | peer | 0 | the *posture*, a number 0..7: P = L0 + 2·L1 + 4·L2 |
| `GOT` | out | device | 0 | acknowledges a step by taking the level of `ASK` |
| `RDY` | out | device | 0 | high only while the device is ready for the next parcel |

Once the device's setup is over, `GOT` and `RDY` are at their idle levels whenever these rules do not say otherwise.

## 3. One step
1. The peer puts the new posture on `L0..L2`.
2. The peer changes `ASK`. This is the request.
3. The device takes the posture, then changes `GOT` to the level `ASK` now has. This is the acknowledgement.
4. The peer keeps the posture and `ASK` unchanged until it has seen `GOT` change, and for the hold time after that.

The posture is therefore valid from before the `ASK` change until after the `GOT` change. `GOT` changes exactly once for each change of `ASK`, after it, and at no other time.

| Time | From | To | Min | Nominal | Max | Kept by |
|---|---|---|---|---|---|---|
| start | `RDY` rises | first posture is put on `L0..L2` | 100 | 400 | 2000, or a pause | peer |
| set-up | posture is put on `L0..L2` | `ASK` changes | 24 | 30 | 60 | peer |
| acknowledge | `ASK` changes | `GOT` changes | more than 0 | none | 100,000 | device |
| hold | `GOT` changes | next posture is put on `L0..L2` | 24 | 60 | 200, or a pause | peer |
| pause | as start or hold, which it replaces | as start or hold | 30,000 | 40,000 | 50,000 | peer |
| ready off | first `ASK` change of the parcel | `RDY` falls | more than 0 | none | 400 | device |

**Pauses.** Up to 3 times in a run the peer pauses: one start or hold time lasts as long as the "pause" line says. This can happen before any step of a parcel, the first one included, in the middle of a group as well as between groups, so with `ASK` at 0 or at 1. Nothing announces it. All wires stay as they are, except that `RDY` still falls in time if the pause follows the first step. Afterwards the parcel goes on as if nothing had happened. The maxima of start, hold and pause are promises about the length of a run (section 7), not a reason to give up: the device has no timeout and waits for the next `ASK` change however long it takes.

**Acknowledging.** There is no reply deadline. The 100,000 ticks are only the time after which the peer gives up for good. Any single acknowledgement may take that long, but all of them together must fit into the time for the whole run (section 7), which allows about 1000 ticks per step on average.

## 4. Coding
**Digits.** A step carries one digit d from 0 to 6, given by the *change* of posture:

    new posture = (old posture + d + 1) mod 8        d = (new posture - old posture - 1) mod 8

The posture thus changes in every step. The old posture for the first step of every parcel is 0.

**Groups.** Four steps form a group. Its digits d1, d2, d3, d4, in the order sent, give a value, most significant digit first:

    value = 343·d1 + 49·d2 + 7·d3 + d4 = 256·mark + byte        (byte is 0..255)

`ASK` rises for d1 and d3 and falls for d2 and d4, so `ASK` and `GOT` are both 0 after every group.

| Mark | Group | Byte |
|---|---|---|
| 1 | HEAD | 16·bay + kind |
| 2 | SERIAL | serial number, 0..255 |
| 3 | BODY | one byte of the body |
| 4 | SEAL-A | high byte of the seal |
| 5 | SEAL-B | low byte of the seal |
| 7 | REST | any value, without meaning |

Other marks are never sent.

## 5. Parcel

    HEAD, SERIAL, BODY (1 to 10 times), SEAL-A, SEAL-B

- There is no length field. The body ends when SEAL-A arrives, and the parcel ends with SEAL-B.
- The peer may insert up to 2 REST groups in a parcel, anywhere after SERIAL and before SEAL-A. The device acknowledges their steps like all others and otherwise ignores them. They are not part of the body or of the seal calculation.
- A parcel has at most 16 groups (64 steps).
- After the acknowledgement of the last step, and the hold time, the peer puts the posture back to 0 **without** changing `ASK`. This is not a step and must not be acknowledged. The peer has done this before it starts the next parcel.

**Bay** is the destination: 1..15 is a single bay, 0 means every bay.

**Kind** says how the body is built. Numbers of more than one byte are sent high byte first.

| Kind | Name | Body |
|---|---|---|
| 0 | SAMPLES | channel (1 byte, 0..255), then 1 to 4 values of 2 bytes each, signed two's complement, -32768..32767 |
| 1 | NOTE | 1 to 10 characters, one byte each, ASCII codes 32..126 |
| 2 | STAMP | seconds (4 bytes, unsigned), then parts (1 byte, 0..199, in 1/200 s) |

Other kinds are never sent.

## 6. Seal (cyclic check)
A 16-bit register R, polynomial 0x9A6B (x^16 + x^15 + x^12 + x^11 + x^9 + x^6 + x^5 + x^3 + x + 1), start value 0x4C21 for every parcel. It covers the **bytes** (not the marks) of HEAD, SERIAL and all BODY groups in the order sent. The bits of each byte are taken **least significant bit first**. For each bit b:

    t = (bit 15 of R) xor b
    R = (R shifted left by 1) and 0xFFFF
    if t = 1:  R = R xor 0x9A6B

The final R is the result, with no inversion and no reversal.

**Example.** Bytes 0x31, 0x07, 0x48, 0x69:

| After | R |
|---|---|
| start | 0x4C21 |
| the 8 bits of 0x31 (1,0,0,0,1,1,0,0) | 0x0229, 0x0452, 0x08A4, 0x1148, 0xB8FB, 0x71F6, 0xE3EC, 0x5DB3 |
| 0x07 | 0x5D7E |
| 0x48 | 0x3BC6 |
| 0x69 | **0x00EC** |

SEAL-A then carries 0x00 and SEAL-B carries 0xEC.

**The seal is not judged by the device.** The logger stores the seal together with the record and sends both as they are, so a record that was damaged in the store arrives with a seal that does not agree with it. The device reports both numbers, the seal received and the one it calculated, and its user compares them. A disagreement changes nothing else, on the wires or in the returned value.

## 7. Exchange
One exchange is one parcel. The peer starts it.

1. `transact` is called with the exchange dict. The device loads its values and then raises `RDY`. There is no limit on how long this takes, other than the limit on the whole run below.
2. The peer sends one parcel. `RDY` stays high until the first `ASK` change and falls within 400 ticks after it.
3. `RDY` stays low until `transact` has been called for the next exchange. It must not rise before that call, and it rises exactly once per exchange.
4. The exchange is over with the `GOT` change for the last step of SEAL-B. `transact` returns after that. Any pause may follow.

**Time for the whole run.** A run has 10 exchanges with at most 456 steps in total. The last `transact` must have returned within 1,190,000 ticks after the end of the device's setup. This time is shared as follows:

| Part | Ticks, at most |
|---|---|
| the peer: all its start, set-up, hold and pause times | 290,000 |
| everything else: all acknowledge times, loading the values before `RDY` rises, and the time between exchanges | 900,000 |

For example, an average of 1000 ticks per acknowledgement uses up to 456,000 ticks and leaves 444,000, or 44,400 per exchange, for loading and the time between exchanges. An average of 2000 ticks would need up to 912,000 and is too slow.

**Exchange dict:** one key, `"bay"`: int, 1..15, the bay for which the user is listening in this exchange.

**Return value of `transact`:**
- If the bay in HEAD is neither 0 nor the `"bay"` of the exchange dict: `None`. All steps of such a parcel are still acknowledged as usual.
- Otherwise a dict with exactly the following keys.

| Key | Value | Present for |
|---|---|---|
| `"kind"` | str: `"SAMPLES"`, `"NOTE"` or `"STAMP"` | all kinds |
| `"bay"` | int, the bay in HEAD (0 for a parcel to every bay) | all kinds |
| `"serial"` | int, 0..255 | all kinds |
| `"channel"` | int, 0..255 | SAMPLES |
| `"values"` | list of 1 to 4 int, -32768..32767, in the order sent | SAMPLES |
| `"text"` | str of 1 to 10 characters | NOTE |
| `"seconds"` | int, 0..4294967295 | STAMP |
| `"parts"` | int, 0..199 | STAMP |
| `"seal"` | int, 0..65535, the seal received (256·SEAL-A + SEAL-B) | all kinds |
| `"calc"` | int, 0..65535, the seal calculated by the device from what it received | all kinds |

## 8. Errors
The protocol has no error handling. There is no refusal, repetition, error signal or timeout for the device. The peer always sends complete parcels built as above; the only irregularity that can occur is a seal that does not agree (section 6). However long the peer pauses (section 3), the device goes on waiting for the next `ASK` change, and `transact` does not return before the parcel is over.

## 9. A complete exchange
`transact` is called with `{"bay": 3}`. The device raises `RDY`. The peer sends a NOTE to bay 3 with serial number 7 and the text "Hi", with one REST group (byte 0x5A) in the middle of the body.

| Group | Mark, byte | Value | Digits | Postures (start: 0) |
|---|---|---|---|---|
| HEAD | 1, 0x31 | 305 | 0 6 1 4 | 1 0 2 7 |
| SERIAL | 2, 0x07 | 519 | 1 3 4 1 | 1 5 2 4 |
| BODY "H" | 3, 0x48 | 840 | 2 3 1 0 | 7 3 5 6 |
| REST | 7, 0x5A | 1882 | 5 3 2 6 | 4 0 3 2 |
| BODY "i" | 3, 0x69 | 873 | 2 3 5 5 | 5 1 7 5 |
| SEAL-A | 4, 0x00 | 1024 | 2 6 6 2 | 0 7 6 1 |
| SEAL-B | 5, 0xEC | 1516 | 4 2 6 4 | 6 1 0 5 |

The first steps on the wires:

1. Posture 1 (`L0`=1). 30 ticks later `ASK` rises. The device takes posture 1 (digit 0), lowers `RDY` within 400 ticks and raises `GOT`.
2. 60 ticks after `GOT` rose: posture 0 (`L0`=0). 30 ticks later `ASK` falls. The device takes posture 0 (digit 6) and lowers `GOT`.
3. Posture 2 (`L1`=1), `ASK` rises, `GOT` rises: digit 1.
4. Posture 7 (`L0`=`L1`=`L2`=1), `ASK` falls, `GOT` falls: digit 4. The group is 0·343 + 6·49 + 1·7 + 4 = 305 = 256·1 + 0x31.

After 28 steps, `ASK` and `GOT` are 0. The peer then puts posture 5 back to 0, and nothing on `GOT` answers that. `transact` returns

    {"kind": "NOTE", "bay": 3, "serial": 7, "text": "Hi", "seal": 236, "calc": 236}
