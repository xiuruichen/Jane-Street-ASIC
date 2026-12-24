# aud judge notes (judge only)

## History
- First version tested RAM monitor mode, which the sigrok decoder does not decode. Rewritten to branch trace mode.
- Second version read Table 27.17 tBTCYC as "11 tcyc". The PDF text layer joins two columns: the rendered page shows min 1, max 1. Corrected to exactly 1 tcyc after viewing the page image (PDF p. 1039).

## Limits
- tcyc 50 to 100 ns: Table 27.7 (PDF p. 1019). AUDCK outputs the peripheral clock (pin table, PDF p. 775), 10 to 20 MHz (Table 5.3, PDF p. 118). In clocks: 3 to 6.
- Duty 40 to 60 %: Table 27.17 tBTCKW. With whole clocks 3 is not reachable (33 or 67 %).
- Data and SYNC change 0 to 2 clocks after the edge: Table 27.17 tBTDH and tBTSH min 0 ns, tBTDD and tBTSD max 40 ns.
- Idle 0011, header 10xx, size rule, compared address starts at 0, nibble order: section 20.3.2 and the AUDATA pin table.
- AUDCK continuous: it is the peripheral clock. The jitter of a period inside 3 to 6 clocks is not checked further.
- MAX_CLKS and TAIL: choices of this round. "Always even" destinations: SH-2E instructions are 16 bits wide.

## Decoder readback (not author-facing)
- libsigrokdecode aud, row dest, prints 0x%08X after the first AUDSYNC-high rising edge that follows an address.
- Derived view: AUDCK is drawn one clock early, because a data change in the same clock as the edge is legal and the decoder samples at the instant of the edge. The raw checks use the same rule (level in the clock before the edge). No other line is changed.
- Second source for nibble order and header codes: the decoder source agrees with the manual.
