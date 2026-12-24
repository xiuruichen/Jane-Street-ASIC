# arm_tpiu judge notes

## Sources

- ARM IHI 0029E, CoreSight Architecture Specification, Appendix D4 (TPIU frame format): Figure D4-1 and Table D4-1 (pp. D4-137 and D4-138), section D4.2.2 and Figure D4-3 (p. D4-140, full frame sync 0x7FFFFFFF, LSB first), section D4.2.4 (p. D4-140, NULL source ID 0x00).
- ARM DDI 0314H, CoreSight Components TRM, chapter 11 (Serial Wire Output): Figure 11-11 and Table 11-12 (p. 11-20), UART frame: start bit low, 8 data bits LSB first, stop bit high, idle high. Section 11.5.3 (text): divisor register CODR, rate = TRACECLKIN / (register + 1). Section 11.5.4: SPPR 0x2 selects NRZ (UART).
- STMicro RM0008 Rev 20, section 31.17.7 (p. 1106, rendered): async trace uses the single pin TRACESWO, shared with JTDO; standard UART (NRZ) capture needs 5 % clock accuracy. Table 234 (p. 1106, rendered): SPP reset value 01 is Manchester, 10 is NRZ; CPSPS bit 0 = 1 by default (port size 1).
- Decoder: the sigrok `arm_tpiu` decoder is used only as the read-back oracle. No value in the judge or the sheet is taken from it.

Document checked: ARM DDI 0314H and IHI 0029E rendered as PNG and read by image. RM0008 p. 1106 rendered. Pin table (RM0008 Table 231, p. 1103) not rendered; see Open doubts.

## Choices (labelled as choices, not spec)

- Chip is the trace source. One pin, P0 = TRACESWO, push-pull output, driven from setup() on, idle high.
- Protocol: UART 8N1, NRZ, 1,000,000 baud, LSB first, no inversion. CODR = 59 gives 60 TRACECLKIN clocks per bit at 60 MHz (DDI0314 11.5.3).
- Judge tolerance: 2 % per bit (59 to 61 clocks). RM0008 allows 5 %; 2 % is chosen so that the decoder's bit sampling stays reliable across a 9.5-bit frame (9.5 bits x 5 % = 0.475 bit at the stop bit, too close to the sampling point). This narrows the spec.
- Stream: continuous. Bytes go back to back from setup() to the last byte of the run. No idle between bytes. The decoder resets its frame buffer on a gap longer than one byte, so idle is narrowed out (decoder-only narrowing).
- Payload on stream 1 (ID change byte 0x03 after sync). End flush: switch to NULL source 0x00 (byte 0x01) and send 0x00 data until the frame is complete, so the last payload byte reaches the decoder.
- Pad rule: an ID change must land on an even slot (0, 2, ... 14). If the next slot is odd, one 0x00 data byte of the current stream goes in first. At the end this 0x00 is a real stream-1 byte, so it is part of the expected payload; the judge accepts exactly payload plus that pad.
- Narrowed for the decoder: no periodic full sync (D4.2.2 allows repeats; the judge does not require them), no halfword sync, no reset of ID mid-stream other than the end flush.

## Limits

| Limit | Value | Judge | Clause |
|---|---|---|---|
| Sync at start | FF FF FF 7F as first 4 bytes after setup() | byte check | D4.2.2, Figure D4-3 |
| Frame | 16 bytes, slot 15 is aux | decoder read-back | Figure D4-1, Table D4-1 |
| Frame ID change | even slot, bit 0 = 1, ID in bits 7:1 | decoder read-back | Table D4-1 |
| UART framing | start low, 8 data LSB first, stop high | start-bit and stop-bit sample check | DDI0314H Table 11-12, Figure 11-11 |
| Bit period | 60 clocks nominal, 59 to 61 accepted | edge grid check, 2 % | DDI0314H 11.5.3 (rate), RM0008 31.17.7 (5 % limit, narrowed to 2 %) |
| Byte gap | 0 (back to back) | gap check, 2 % of 600 clocks | Choice (continuity, decoder narrowing) |
| P0 output | driven from setup() on | driven-level check | RM0008 31.17.7 (TRACESWO on the pin, text) |
| Trace content | payload exactly as sent, stream 1 | decoder read-back exact | D4.2 and Table D4-1 |
| Run cap | 3,000,000 clocks (50 ms) | harness | Choice |
| Run tail | 40,000 clocks after last transact returns | harness | Choice |

## Restrictions that come from the decoder

- The decoder reads only stream 1 (default `stream` option). Nothing on other streams is read back.
- The decoder needs the stream to be continuous and frames contiguous (see Choices).
- The decoder output is exact payload bytes, so the 0x00 pad is read back as payload and expected.

## Transactions

Three transactions, each `{"data": [bytes]}`, with 4 to 12 bytes, values 0 to 255. Random per seed. The judge checks at least 3 different transactions.

## Selftest

Run: `~/polyglot/.venv/bin/python judge.py` in `~/blind-judge/arm_tpiu` with PYTHONPATH set to the lyrebird-pin sw and blind directories. Exit 0.

Accepted (4):
- spec waveform, three transactions, sync first: accepted
- legal pad before the ID 0 switch (odd payload length): accepted
- legal fastest bit, 59 clocks: accepted
- legal slowest bit, 61 clocks: accepted

Rejected (11):
- bit 62 clocks (3.3 %): edge grid, "an edge at clock 562 is 62 clocks after its start bit, not a whole number of 60-clock bit times"
- start bit of byte 2 driven 30 clocks late (edge on the wrong half of the cell): "byte 2 starts +30 clocks off the 600-clock byte grid"
- stop bit of byte 6 driven low (framing): "stop bit sampled low (framing error, 8N1 needs a high stop bit)"
- idle of 600 clocks before byte 6: "byte 6 starts +600 clocks off the 600-clock byte grid"
- no sync packet (trace starts 03 20 82 3c): "expected the full frame sync FF FF FF 7F"
- no bytes after setup(): "TRACESWO never went low after setup(): no byte was sent"
- aux bit 1 wrong (decoder-only read-back): sigrok read 0x83 for expected 0x82
- payload on stream 2: "sigrok arm_tpiu read nothing, expected ..."
- no flush (last frame incomplete): "sigrok arm_tpiu read ... expected ... 0x88 0x75 ..." (last bytes missing)
- payload byte bit 3 flipped (read-back): sigrok read 0xf9 for expected 0xf1
- P0 released after setup(): "TRACESWO not driven from setup() on"

Selftest passed. Exit 0.

## Seeds

`python judge.py --seeds`: 20 seeds (0 to 19), all accepted. "20 seeds passed". Exit 0.

## Open doubts

- The pin table (RM0008 Table 231, p. 1103) was not rendered. The claim that TRACESWO sits on P0 and needs no further pin setup rests on the RM0008 text only.
- CODR address and divisor (DDI0314 11.5.3) come from text, not a rendered page. The divisor is a setting, not a limit.
- Whether the STM32 TPIU emits exactly the generic CoreSight D4 frame layout is not stated in RM0008; the judge assumes it.
- Periodic full sync (D4.2.2) and halfword sync are not tested.
- The 2 % tolerance is a judge choice, not a spec number.

## Not done

- No hardware or RTL check. Only the judge selftest and seeds ran.
- No periodic sync, no halfword sync, no idle between bytes.
- ID change in slot 14 (the repeat-in-next-frame rule) is produced only when the end flush lands on slot 14. It is not tested on its own.
- No commit, no push.
