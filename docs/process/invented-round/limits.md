# Limits of the wires

This is all that the inventors are told about the device under test. They are not told what the device is.

One tick is 1/60 of a microsecond. All times are in ticks.

- **Wires:** at most 12 in total. Of these, at most 8 may be driven by the device (shared ones included), and at most 4 may be shared by both sides.
- **Time grid of the device:** it changes and samples wires on a grid of 2 ticks and sees every wire 3 ticks late. Every time that the device must keep has a tolerance of at least 6 ticks either way.
- **Fastest regular pattern the device sends or follows** (a clock with data): each level lasts at least 15 ticks.
- **Shortest bit or symbol** when the device must measure pulses, or must compute something for each bit: 40 ticks.
- **Reply time:** the shortest deadline that may be asked of the device is 60 ticks after the last edge of the message it reacts to. The row of the grid says which range applies.
- **Message size:** at most 24 bytes in one message, and at most 32 bytes of memory or registers that the device has to keep.
- **Check field:** at most 32 bits.
- **The user's computer** sits behind the device on a slow link. It hands over the values of an exchange before the exchange begins and collects the result afterwards. Handing over takes at least 800 ticks and often several thousand. It can never help during an exchange, so everything the device decides inside an exchange follows from the wires and from the values it was given before.
- **Whole run:** at most 1,200,000 ticks for all exchanges together, better about 300,000.

## Where the numbers come from

This part was not given to the inventors.

| Limit | Source |
|---|---|
| Wires | 16 protocol pins, of which 8 are bidirectional, 5 are inputs and 3 are outputs (`docs/host.md`). The limit of 12 keeps every mix of directions connectable. |
| Grid of 2 ticks, 3 ticks late | At least 2 clocks per instruction (`docs/isa.md`), 2 flip-flops at each input, and 1 clock in the bench. |
| 15 ticks per level | 7 instruction times for one half of a clock period. |
| 40 ticks per symbol | 20 instruction times. |
| 60 ticks for a reply | 30 instruction times. |
| At most 600 ticks for a reply | Measured on the bench: reading one word over the host interface takes 462 clocks and writing one takes 398. A host program cannot do both within 600 clocks, so the chip has to decide by itself. |
| 24 and 32 bytes | The chip has 512 words of data memory for both engines. Longer messages would lengthen the runs without testing anything new. |

The organiser chose these numbers and knows the chip. They exclude protocols that are faster than the chip can compute. They are therefore part of the claim: the round tests invented protocols **within these limits**, not any protocol whatsoever.
