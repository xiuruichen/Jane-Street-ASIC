# MOORLINE: one-way mooring-line reports over two stepping lanes

## Purpose
A sensor box on a ship's winch (the **device**) reports the state of up to eight mooring lines to a display on the bridge (the **peer**). The path is one way: the device sends, the peer only listens and never answers. There is no clock wire. Information lies in *which* of two lanes changes at each step, and at least one lane changes at every step. A third wire wakes the display before a report.

One tick is 1/60 µs. All times are in ticks.

## Wires

| Name | Kind | Driven by | Idle level | Use |
|---|---|---|---|---|
| WAKE | out | device | 0 | high during an exchange |
| LEFT | out | device | 0 | lane |
| RIGHT | out | device | 0 | lane |

From the end of the device's setup on, all three are at their idle levels whenever no exchange is running. LEFT and RIGHT change only while WAKE is high. Wires make no changes other than those described here.

## Steps, figures and numbers
A **step** is a change of one lane or of both. There are three steps:

| Step | What changes |
|---|---|
| 0 | LEFT only |
| 1 | RIGHT only |
| 2 | LEFT and RIGHT |

A lane that changes goes to its opposite level; the other lane keeps its level. In a step 2 either lane may change first (see "skew"). The **time of a step** is the time of its first edge.

A **figure** is a value 0 to 7, sent as two steps: first `value div 3`, then `value mod 3`:

| Figure | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | divider |
|---|---|---|---|---|---|---|---|---|---|
| Steps | 0,0 | 0,1 | 0,2 | 1,0 | 1,1 | 1,2 | 2,0 | 2,1 | 2,2 |

The **divider** separates the sections of a frame. It is not a figure and has no value.

A number that takes several figures is written in base 8 with a fixed count of figures, **most significant figure first**, with leading zeros.

## Frame
Every frame consists of, in this order:

1. **Start mark**: with both lanes low, LEFT rises alone; then RIGHT rises alone. Both lanes are now high.
2. **Header**, 5 figures: kind (1 figure), copy (1), tally (1), station (2).
3. Divider.
4. **Body**, by kind (below). It may be empty; both dividers are sent even then.
5. Divider.
6. **Check**, 4 figures.
7. **Homing**: the lanes hold their levels after the last step of the check. Then every lane that is high goes low, both together if both are high. If both lanes are low already, nothing changes on them.

| Kind | Name | Body, in this order (figures) | Frames |
|---|---|---|---|
| 1 | LOAD | line (1), tension (5), trend + 256 (3) | 1 |
| 2 | ALARM | line (1), cause (1), peak (5) | 2 |
| 3 | LABEL | line (1), number of characters − 1 (1), then for each character, first one first: ASCII code − 32 (2) | 1 |
| 4 | TRACE | line (1), number of readings − 1 (1), then each reading, first one first (4) | 1 |
| 5 | ALIVE | empty | 1 |

- **copy** is 0, except in the second frame of an ALARM, where it is 1. The two frames of an ALARM are otherwise equal except for their check.
- **tally** is kept by the device. It is 0 in the first exchange after setup and grows by 1 with each exchange (not with each frame); after 7 comes 0.

## Check
Number all figures of header and body in the order sent, i = 1, 2, 3, ..., without the dividers. Let f(i) be figure i.

- Weight of figure i: `w(i) = 7 + 11 × (i − 1)`, that is 7, 18, 29, 40, ...
- `W` = sum of `(f(i) + 1) × w(i)` over all these figures
- **check = 4092 − (W mod 4093)**, sent as 4 figures, most significant first

Example: LOAD, copy 0, tally 2, station 19, line 3, tension 5000, trend −12.
Station 19 is 23 in base 8; tension 5000 is 11610; trend + 256 = 244 is 364.

| i | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12 | 13 | 14 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| f(i) | 1 | 0 | 2 | 2 | 3 | 3 | 1 | 1 | 6 | 1 | 0 | 3 | 6 | 4 |
| w(i) | 7 | 18 | 29 | 40 | 51 | 62 | 73 | 84 | 95 | 106 | 117 | 128 | 139 | 150 |
| product | 14 | 18 | 87 | 120 | 204 | 248 | 146 | 168 | 665 | 212 | 117 | 512 | 973 | 750 |

W = 4234, W mod 4093 = 141, check = 4092 − 141 = **3951**, which is 7557 in base 8: figures 7, 5, 5, 7.

## Times

| Time | From | To | Min | Nominal | Max |
|---|---|---|---|---|---|
| Wake lead | WAKE rises | LEFT rises (start mark of the first frame) | 240 | 300 | 360 |
| Start mark, first part | LEFT rises | RIGHT rises | 84 | 96 | 108 |
| Start mark, second part | RIGHT rises | first step of the header | 132 | 144 | 156 |
| Step interval | time of a step | time of the next step, from the first step of the header to the last step of the check | 40 | 48 | 56 |
| Skew | first edge of a step 2 or of a homing with two lanes | edge of the other lane | 0 | 0 | 6 |
| Homing | time of the last step of the check | first falling edge of the homing (only if a lane is high) | 128 | 144 | 160 |
| Copy gap (ALARM) | time of the last step of the check of frame 1 | LEFT rises (start mark of frame 2) | 640 | 720 | 800 |
| Wake end | time of the last step of the check of the last frame | WAKE falls | 216 | 240 | 264 |
| Rest | WAKE falls | WAKE rises for the next exchange | 400 | – | – |

## The exchange
The device starts each exchange once `transact` is called for it, and not before. In each exchange WAKE rises once, the one or two frames are sent, and WAKE falls once. WAKE stays high between the two frames of an ALARM.

The device itself keeps the rest time, even if `transact` is called earlier. The peer gives up if WAKE has not risen **150,000 ticks** after the call of `transact`. A whole run has at most 12 exchanges and must be over within 1,200,000 ticks.

`transact` returns after WAKE has fallen.

**Errors:** there are none. The peer sends nothing, so the device learns nothing of whether a frame was received; it never repeats anything except the second frame of an ALARM. Values given to `transact` are always in range.

### Exchange dict
Every dict has `"kind"` (int 1 to 5) and `"station"` (int 0 to 63). The other keys depend on the kind, and only those listed are present:

| Kind | Keys |
|---|---|
| 1 LOAD | `"line"` int 0 to 7; `"tension"` int 0 to 32767; `"trend"` int −256 to 255 |
| 2 ALARM | `"line"` int 0 to 7; `"cause"` int 0 to 7; `"peak"` int 0 to 32767 |
| 3 LABEL | `"line"` int 0 to 7; `"text"` str of 1 to 8 characters, each with an ASCII code of 32 to 95 |
| 4 TRACE | `"line"` int 0 to 7; `"readings"` list of 1 to 8 ints, each 0 to 4095 |
| 5 ALIVE | none |

### Return value
Always a dict with exactly two keys:

- `"tally"`: int, the tally sent in this exchange
- `"checks"`: list of int, the check of each frame in the order sent: two values for ALARM, one for every other kind

## One complete exchange
The third exchange after setup (so tally 2), called with
`{"kind": 1, "station": 19, "line": 3, "tension": 5000, "trend": -12}`.

Times are nominal, counted from the rise of WAKE. Levels are written LEFT RIGHT.

| Time | Event |
|---|---|
| 0 | WAKE rises; lanes 00 |
| 300 | LEFT rises: 10 |
| 396 | RIGHT rises: 11 |
| 540 | first step of the header; a step follows every 48 ticks |

| Part | Figure | Steps | Levels after each step |
|---|---|---|---|
| kind | 1 | 0,1 | 01 00 |
| copy | 0 | 0,0 | 10 00 |
| tally | 2 | 0,2 | 10 01 |
| station | 2 | 0,2 | 11 00 |
| | 3 | 1,0 | 01 11 |
| divider | – | 2,2 | 00 11 |
| line | 3 | 1,0 | 10 00 |
| tension | 1 | 0,1 | 10 11 |
| | 1 | 0,1 | 01 00 |
| | 6 | 2,0 | 11 01 |
| | 1 | 0,1 | 11 10 |
| | 0 | 0,0 | 00 10 |
| trend + 256 | 3 | 1,0 | 11 01 |
| | 6 | 2,0 | 10 00 |
| | 4 | 1,1 | 01 00 |
| divider | – | 2,2 | 11 00 |
| check | 7 | 2,1 | 11 10 |
| | 5 | 1,2 | 11 00 |
| | 5 | 1,2 | 01 10 |
| | 7 | 2,1 | 01 00 |

These are 40 steps; the last is at 540 + 39 × 48 = 2412. Both lanes are low after it, so the homing changes nothing. (Had the levels been 10, LEFT would fall at 2556.) WAKE falls at 2652.

`transact` returns `{"tally": 2, "checks": [3951]}`.
