# Protocol sheet: arm_tpiu (CoreSight trace port, UART)

## Spec

The chip is a CoreSight TPIU trace source. It sends formatted trace frames on the one-pin asynchronous trace output, TRACESWO, as UART 8N1 at 1,000,000 baud.

Sources: ARM IHI 0029E, Appendix D4 (frame layout, D4.2.2 sync, D4.2.4 NULL source); ARM DDI 0314H chapter 11 (UART frame, Table 11-12); STM32 RM0008 Rev 20, section 31.17.7 (TRACESWO on the single pin).

## Chip role

The chip is the trace source. It drives the line; the bench only listens.

## Pins

- P0: TRACESWO, output, push-pull. Drive P0 from setup() on. Idle level high.
- No other pin is used.

## Polarity and bit order

- Idle high. Start bit low, 8 data bits, LSB first, stop bit high.
- Not inverted.
- A byte is 10 bits: start, D0 to D7 (D0 first), stop.

## Rate

- 1,000,000 baud, 8N1, no parity.
- One bit is 60 clocks at 60 MHz. Set the TRACECLKIN divisor so that one bit is 60 clocks (CODR = 59).

## Timing

- Bit period: 60 clocks, 59 to 61 clocks accepted.
- Byte to byte: the next start bit falls 600 clocks after the previous start bit, within 12 clocks. Bytes are back to back.
- Edges fall on bit boundaries.
- P0 is driven high at setup() return and stays driven for the whole run.

## Sequence

1. After setup(): send the full frame sync bytes FF FF FF 7F, in that order.
2. Send an ID change to stream 1: byte 0x03 (bit 0 = 1, ID 1 in bits 7:1).
3. For each transaction, send its bytes as stream-1 data (rules below).
4. At the end of the run: switch to NULL source ID 0 (byte 0x01), then send 0x00 data bytes until the 16-byte frame is complete.
5. The line may stay high after the last byte.

## Frame rules (the chip packs frames of 16 bytes)

- A frame is 16 bytes: slots 0 to 14, then the aux byte in slot 15.
- Odd slots (1, 3, ... 13) are data only. Each carries one byte of the current source unchanged.
- Even slots (0, 2, ... 14) carry an ID change or one data byte:
  - Data byte b: the slot carries b with bit 0 cleared; the aux bit for that slot (aux bit n for slot 2n) carries b bit 0.
  - ID change to id: the slot carries (id << 1) | 1; the aux bit for that slot is 0. The new ID applies to the next byte.
- An ID change needs an even slot. If the next slot is odd, first send one 0x00 data byte of the current stream, then the ID change.
- An ID change to ID 14 in slot 14 takes effect only in the next frame. Repeat that ID change in slot 0 of the next frame.
- Aux bit 7 is always 0.

## Transactions

- Three transactions, each a dict with exact key "data": a list of 4 to 12 integers, each 0 to 255.
- Values are random per run.

## transact and waits

- transact(kit, txn) queues the bytes of txn as stream-1 data in the order given, applying the frame rules above.
- transact returns None. There is no reply. No wait is required between transactions; the stream stays back to back.

## Allowed gaps

- None between bytes. A gap between two bytes is a failure.
- The line may idle high after the last byte of the run.

## Run

- Run cap: 3,000,000 clocks (50 ms).
- Tail: 40,000 clocks after the last transact returns, for the end flush in step 4 to finish.
