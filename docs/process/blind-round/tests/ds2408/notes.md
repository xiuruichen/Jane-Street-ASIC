# ds2408 judge notes (DS2408)

## Sources

- Device: Maxim DS2408 datasheet, 39 pages, `~/blind-refs/specs/ds2408.pdf` (from the web archive copy of https://datasheets.maximintegrated.com/en/ds/DS2408.pdf). AC table p. 2 and 3, notes p. 4, register map p. 8, control functions p. 13 to 18, reset p. 24, examples p. 33 and 34.
- Readback: sigrok `onewire_link`, `onewire_network` and `ds2408` from libsigrokdecode 0.5.3. The decoder is only the oracle. No limit or device behaviour is taken from it, except the restrictions listed below.
- The first draft used generic 1-Wire limits. The datasheet's own limits differ (reset low, slot, recovery, write-1 low) and are now used.

## Device model

- Registers 0088h (PIO logic state) and 0089h (output latch). Logic state is the latch AND the outside level C3h, because a latch bit of 1 turns the open-drain output off. The C3h pattern is the judge's choice. The latch starts at FFh.
- Channel access write takes the new state and its inverse, updates the latch, then sends AAh and the pin status. The chip stops after AAh. A wrong inverse gives FFh until reset.
- The read stops after 0089h. The rest of the register page and its CRC-16 are not modelled and not asked for.
- A device 0 is valid 0.5 us after the falling edge and is released 16 us after it, the shortest legal hold (tSPD 15 us minimum), so a chip that samples late reads ones and fails.

## Limits (datasheet p. 2 and 3, standard speed)

The chip's pads are 3.3 V, so the rows for a pull-up voltage above 4.5 V do not apply.

| Limit | Value | Judge |
|---|---|---|
| tRSTL | 660 to 720 us | inclusive |
| tPDH, tPDL (device) | 15 to 60, 60 to 280 us | the model starts presence below 60 us |
| reset high | no table entry; p. 24 asks for 480 us on a mixed bus | strictly more than 480 |
| tW1L, tRL | 5 to 15 us | strictly less than 15 |
| tW0L | 60 to 120 us | strictly less than 120 |
| tSLOT | 65 us minimum | inclusive |
| tREC | 5 us minimum | inclusive |

## Restrictions that come from the decoder

- An edge exactly at 480, 15 or 120 us is lost or read the other way by `onewire_link`, so those limits are strict, and the sheet says so.
- `onewire_link` accepts no new slot within 480 us after a reset. The DS2408 alone would allow 345 us (p. 24: tPDHMAX + tPDLMAX + tRECMIN). The sheet asks for 480 us with the reason the datasheet itself gives.
- The `ds2408` decoder labels every byte after the confirmation as a new success or failure, so the pin status byte is not read.

## Selftest

`python judge.py` accepts the normal, the legal-minimum and the legal-maximum waveform and rejects 13 planted faults. `python judge.py --seeds` accepts 20 random draws. The transactions hold 224 slots, about 26 ms; the cap is 100 ms.
