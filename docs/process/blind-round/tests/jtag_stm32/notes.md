# jtag_stm32 judge notes

## Sources
- ST RM0008 Rev 20 (`~/blind-refs/specs/stm32_rm0008.txt`): 31.5 (two TAPs in series, BYPASS for the unused one, one extra bit in DR scans), 31.6.3 (ID code), 31.7 and Table 221 (data registers). ARM IHI 0031D (`arm_ihi0031d.txt`), B3.4: results come with the next scan, WAIT, RDBUFF.
- Readback: sigrok `jtag` and `jtag_stm32` from libsigrokdecode 0.5.3, used as the oracle only.

## Choices
- The bench is the target, with both TAP controllers in one state machine (they share TCK and TMS).
- An access port access is busy for a drawn number of the following scans, 0 to 3. At least two of the first five are busy. Counting scans and not time makes the test independent of the TCK rate.
- After WAIT, and after a write, the data bits are random, because the specification leaves them undefined.
- FAULT and sticky errors do not occur. DP and AP registers that the test does not use are not modelled.
- SELECT is written with 0, so only bank 0 of access port 0 is used. TAR does not increment (CSW has AddrInc 0).

## Limits
RM0008 has no JTAG timing. A search of the STM32F103 datasheet text for JTAG and TCK also found none. The limits (50 ns high and low, one clock of set-up and hold) are chosen for this bench, and the sheet says so. Rule 5 of the round therefore has no specification limit to check here.

## Decoder
- It returns to idle after each DR scan, so it needs an IR scan before every DR scan. The sheet asks for this. It is legal, but a real probe leaves the scan out.
- The `jtag` decoder it sits on inserts a bit when a scan passes through Pause and back to Shift. The sheet excludes the Pause states.
- Its `ABORT` output looks at the wrong direction, so the test has no ABORT.
- Every line of the class `command` is compared, WAIT answers included.

## Selftest
`python judge.py` accepts nine legal waveforms and rejects 26 planted faults. The decoder alone notices one inverted data bit. `python judge.py --seeds` accepts 20 random draws.

## Open doubts
- TDO is low when the target does not drive it. A real board has no defined level there.
