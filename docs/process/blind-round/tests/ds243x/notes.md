# ds243x judge notes (DS2433)

## Sources

- Device: Maxim DS2433 datasheet, 23 pages, `~/blind-refs/specs/ds2433.pdf` (from the web archive copy of https://datasheets.maximintegrated.com/en/ds/DS2433.pdf). Commands p. 6 to 9, worked example p. 10, signaling p. 16 to 18, CRC-16 p. 19, regular-speed AC table p. 20, notes p. 21.
- Readback: sigrok `onewire_link`, `onewire_network` and `ds243x` from libsigrokdecode 0.5.3. The decoder is only the oracle. No limit or device behaviour is taken from it, except the restrictions listed below.
- The first draft took its device model from the decoder. It was wrong against the datasheet (8-byte scratchpad, CRC after read scratchpad, AAh after the copy, 10 ms copy time) and was rewritten.

## Device model

- 512 bytes, target address masked to 9 bits, 32-byte scratchpad.
- Write scratchpad sends the inverted CRC-16 only when offset 11111b has been written. The judge writes the last 8 bytes of a page, so the CRC is always sent and E/S is 1Fh.
- Read scratchpad sends TA1, TA2, E/S and the data, then ones. It sends no CRC.
- Copy needs the matching TA1, TA2 and E/S, sets the AA flag, takes 5 ms, then sends 0, 1, 0, 1 until reset. The chip does not read that pattern.
- A device 0 is valid 0.5 us after the falling edge and is released 16 us after it. That is the shortest legal hold (tRDV 15 us, tRELEASE from 0 us), so a chip that samples late reads ones and fails.

## Limits (all datasheet p. 20)

| Limit | Value | Judge |
|---|---|---|
| tRSTL | 480 to 960 us | inclusive |
| tPDHIGH, tPDLOW (device) | 15 to 60, 60 to 240 us | the model starts presence below 60 us |
| tRSTH | 480 us minimum | strictly more |
| tLOW1, tLOWR | 1 to 15 us | strictly less than 15 |
| tLOW0 | 60 to 120 us | strictly less than 120 |
| tSLOT | 60 to 120 us | strictly more than 60; the high time after a slot has no maximum (p. 17) |
| tREC | 1 us minimum | inclusive |
| copy | 5 ms maximum programming time | at least 5 ms released |

## Restrictions that come from the decoder

An edge exactly on a limit is lost or read the other way by `onewire_link`, so the judge asks for "more than" or "less than" at 480, 60, 15 and 120 us, and the sheet says so. The author loses at most one clock.

## Selftest

`python judge.py` accepts the normal, the legal-minimum and the legal-maximum waveform and rejects 12 planted faults. `python judge.py --seeds` accepts 20 random draws. The transactions hold at most 448 slots, about 45 ms at 70 us a slot; the cap is 100 ms.
