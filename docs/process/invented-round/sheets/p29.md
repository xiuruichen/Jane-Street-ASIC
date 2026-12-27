# Carousel Link: one-wire link between a filling station and its dosing heads

## 1. Purpose
A filling station (the **peer**) talks to dosing heads over one shared wire. It reads a head's gauges, orders doses and sends notices. You build one **head** (the **device**). The peer starts every exchange with one message; the head checks it, decides, and either sends one reply or stays silent.

All times are in ticks (60 ticks = 1 microsecond). Exchanges are numbered from 0.

## 2. Wires

| Name | Kind | Driven by | Idle level |
|---|---|---|---|
| `LINE` | `bidir1` | peer and device in turn; rests at 1 while nobody drives it | 1 (device not driving) |
| `READY` | `out` | device, always | 0 |

`READY` = 1 means: the device is ready for the next exchange and has all its values loaded.

## 3. Coding: the carousel
Information lies in the time between one edge of `LINE` and the next. Such a time is an **interval**, whatever the level. There are three widths:

| Width | min | nominal | max |
|---|---|---|---|
| S | 50 | 60 | 70 |
| M | 90 | 100 | 110 |
| L | 130 | 140 | 150 |

The limits hold for both senders and for each interval separately, from edge to next edge.

The widths stand in a circle: S -> M -> L -> S. **Each data bit is one interval**, and its width depends on the width of the interval before it:

- bit **0**: one step forward (after S comes M, after M comes L, after L comes S);
- bit **1**: two steps forward (after S comes L, after M comes S, after L comes M).

So a data interval never has the same width as the one before it. A repeated width is a mark.

A message, in either direction, is:

1. **Opening mark**: `LINE` falls from rest; a low interval L, then a high interval L.
2. **Data bits**, one interval each. The first one steps from the L of the opening mark. The levels simply go on alternating.
3. **Closing mark**: one interval of the same width as the last data interval.

The number of data bits is a multiple of 8, so the closing interval is low and the message ends with a rising edge to the rest level. This is the message's **last edge**.

Bytes are sent in the order of section 4, each with its **most significant bit first**. Numbers of two bytes are sent **low byte first**.

## 4. Messages

**From the peer** (4 to 10 bytes):

| Byte | Content |
|---|---|
| 0 | 16 x head + kind (head 0..15, kind 0..15) |
| 1 | tag, 0..255, chosen by the peer |
| 2 .. | data, 0 to 6 bytes |
| last two | CHECK, low byte first |

Head 15 means "all heads". The length is not sent: the closing mark shows it.

| Kind | Name | Data |
|---|---|---|
| 1 | READ | 1 byte: gauge number |
| 2 | DOSE | 3 bytes: valve number, amount low byte, amount high byte |
| 3 | NOTICE | 1 to 6 bytes of any content |
| others | unknown | 0 to 6 bytes |

**From the device** (4 or 6 bytes):

| Byte | Content |
|---|---|
| 0 | 16 x own head number + answer code |
| 1 | the tag of the message being answered |
| 2, 3 | value, low byte first; **only if the answer code is 0** |
| last two | CHECK, low byte first |

## 5. Check rule
Let b0, b1, ... be all bytes of a message before CHECK. Byte number i has the weight 37 + 22 x i (37, 59, 81, 103, 125, 147, 169, 191).

    S     = start + 37*b0 + 59*b1 + 81*b2 + ...
    CHECK = 65535 - (S mod 65536)

For a message from the peer, start = 11000. For a reply, start = the CHECK of the message being answered.

Example: the peer sends READ to head 5, tag 60, gauge 2. The bytes are 81, 60, 2.
S = 11000 + 2997 + 3540 + 162 = 17699; CHECK = 47836 = 0xBADC. On the wire (hex): `51 3C 02 DC BA`.

## 6. What the device does with a message
Take the first case that applies.

| Case | Reply | `status` |
|---|---|---|
| **Broken off**: before the closing mark is complete, `LINE` stays at one level for more than 200 ticks (section 7) | none | `"broken"` |
| **Damaged**: closing mark received, but CHECK is wrong | none | `"damaged"` |
| Head is 15, any kind | none | `"noted"` |
| Head is neither 15 nor the device's own | none | `"other"` |
| Own head, kind 3 | none | `"noted"` |
| Own head, any other kind | yes | `"answered"` |

The head is thus judged before the kind: READ, DOSE, NOTICE and unknown kinds can all arrive for head 15 or for another head. None of them is answered, and a NOTICE to another head gives `"other"`.

Answer code of the reply; again the first line that applies (a DOSE of exactly `limit` is accepted, with value 0; the valves are numbered 0 to `valves` - 1):

| Code | Condition | Value |
|---|---|---|
| 1 | kind is not 1 or 2 | - |
| 4 | READ without exactly 1 data byte, or DOSE without exactly 3 | - |
| 2 | READ with gauge number above 3, or DOSE with valve number >= `valves` | - |
| 3 | DOSE with amount > `limit` | - |
| 0 | READ | `gauges[gauge number]` |
| 0 | DOSE | `limit` - amount |

The peer never sends a complete message with a wrong opening mark, with a number of bits that is not a multiple of 8, or with fewer than 4 or more than 10 bytes.

## 7. Course of an exchange and times

1. After `transact` is called and its values are loaded, the device sets `READY` to 1. `LINE` must be high and not driven by the device at that moment.
2. The peer starts its message. `READY` stays 1 until the first falling edge of the message, then goes to 0, and stays 0 until `transact` has been called for the next exchange.
3. The peer sends its message and hands `LINE` over.
4. The device replies or stays silent. While it stays silent it does not drive `LINE` at all, not even high.

| Time | min | nominal | max | Measured from -> to |
|---|---|---|---|---|
| Start of the message | 200 | 600 | 1500 | `READY` rises -> first falling edge by the peer (may be longer) |
| `READY` goes low | 0 | 40 | 400 | first falling edge by the peer -> `READY` falls |
| Peer lets go | 20 | 40 | 60 | last edge of the peer's message (peer still drives 1) -> peer stops driving |
| Device keeps off | 100 | - | - | last edge of the peer's message -> device starts to drive `LINE` at any level |
| **Reply time** | 120 | 300 | 480 | last edge of the peer's message -> first falling edge of the reply |
| Device lets go | 20 | 40 | 60 | last edge of the reply (device still drives 1) -> device stops driving |

The device may drive `LINE` high before the first falling edge of its reply, but not earlier than "device keeps off" allows. From that first falling edge until it lets go it drives `LINE` without a break. After the last edge of the reply it drives 1 until it lets go, so `LINE` stays high with no further edge. It sends exactly one reply and drives `LINE` at no other time.

**Broken-off messages.** The peer sometimes stops in the middle of a message, in any interval from the first to the closing one. No edge then ends that interval in time:

- if it stops while `LINE` is high, `LINE` simply stays high;
- if it stops while `LINE` is low, `LINE` stays low for 300 to 600 ticks (nominal 400) after the last falling edge. Then the peer lets go and `LINE` rises to rest. This rise belongs to no message.

The peer sends nothing more in that exchange. The device does not reply and must handle the next exchange normally.

A run has 12 exchanges. The peer waits for `READY` as long as needed, but the whole run must be over within 1,200,000 ticks.

## 8. Interface

`transact` gets a dict with exactly these keys:

| Key | Type | Range |
|---|---|---|
| `head` | int | 0..14, the device's own head number |
| `gauges` | list of 4 int | each 0..65535 |
| `valves` | int | 1..8 |
| `limit` | int | 1000..60000 |

The values hold for this exchange only, and all may differ in the next one.

`transact` returns after the exchange is over on the wires: after the device has let go of `LINE`, or, if it stays silent, after the message has ended or been broken off and `LINE` is high. It returns a dict with exactly these keys:

| Key | `"answered"` | `"noted"`, `"other"` | `"damaged"`, `"broken"` |
|---|---|---|---|
| `status` | `"answered"` | `"noted"` or `"other"` | `"damaged"` or `"broken"` |
| `kind` | kind received (int) | kind received (int) | None |
| `tag` | tag received (int) | tag received (int) | None |
| `data` | data bytes received, list of int in the order received, without CHECK; `[]` if there are none | the same | `[]` |
| `answer` | answer code sent (int) | None | None |

## 9. A complete exchange
Values: `{"head": 5, "gauges": [10, 20, 1234, 40], "valves": 4, "limit": 5000}`

The device raises `READY`; 600 ticks later the peer sends `51 3C 02 DC BA`. Intervals, beginning with a low one:

    opening  L L
    51       S L S L S M L M
    3C       L S L M S L S M
    02       L S M L S M S M
    DC       S L S L M S M L
    BA       M L M S L S L S
    closing  S

These are 43 intervals, nominally 4300 ticks. `READY` falls about 40 ticks after the first edge. The peer lets go 40 ticks after its last edge.

The CHECK is right, the head is the device's own, and gauge 2 holds 1234 = 0x04D2. The reply bytes before CHECK are 80, 60, 210, 4.
S = 47836 + 2960 + 3540 + 17010 + 412 = 71758; mod 65536 = 6222; CHECK = 59313 = 0xE7B1.
300 ticks after the peer's last edge the device sends `50 3C D2 04 B1 E7`:

    opening  L L
    50       S L S L S M L S
    3C       M L M S L M L S
    D2       L M L M L S L S
    04       M L S M L M L S
    B1       L S L M L S M S
    E7       L M S M L M S L
    closing  L

These are 51 intervals, nominally 5380 ticks. The device lets go 40 ticks after its last edge, and `transact` returns

    {"status": "answered", "kind": 1, "tag": 60, "data": [2], "answer": 0}
