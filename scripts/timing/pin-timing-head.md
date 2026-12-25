# When can the pins of a program change?

<!-- Generated: python scripts/timing/pintiming.py --table docs/verification/pin-timing.md. Edit scripts/timing/pin-timing-head.md. -->

`scripts/timing/pintiming.py` answers this before a program runs. It reads the assembled program, follows every path through it and gives the smallest and largest number of clocks between each two consecutive pin events. The tool is tested, not proved.

```
python scripts/timing/pintiming.py sw/firmware/uart_tx.pasm            # readable report
python scripts/timing/pintiming.py sw/firmware/uart_tx.pasm --json     # the same for every pin, as JSON
```

`pasm --timing` ([pasm.md](../pasm.md#timing-analysis---timing)) is older and answers another question: how many ticks an instruction, a block or a loop takes. It knows nothing about pins.

## What is an event

- Side-set, `SET PINS`, `SET PINDIRS` and `MOV` from `NULL`: an event when the pin really goes to another state (0, 1 or not driven).
- `OUT` and every other `MOV` to pins: always an event, also when the data repeats the old value. This is the moment at which the pin takes the next data value.
- The bits of the line coder are not listed. They change only on ticks, at least one tick apart, and depend on the data.

## Classes of a gap

| Class | Meaning |
|---|---|
| fixed | one path length. With a fractional divider the gap varies by the 1 clock of the divider; for dividers below 3 with a fraction, the first gaps by 1 more |
| bounded | several path lengths, all known: a minimum and a maximum |
| anchored | waits for an input pin, so it has no maximum; but the time from the end of the wait to the pin event is bounded |
| data | no maximum, because the program repeats a loop as often as a data word says |
| host | no maximum, because the program waits for a word from the host, for room in a queue or for an interrupt flag |
| unknown | the tool ran into a limit or an instruction it cannot follow, and says so |

*Host never late* is the same analysis under the assumption that a word, or room for one, is always there when the program asks.

## Requirements in a program

A program can state what it needs. The assembler sees a comment; the tool prints `PASS` or `FAIL` and ends with status 2 on a failure. A requirement that matches no gap fails.

```
; .pintiming data_bit: pin 14 from bit to bit = 1 us
; .pintiming high_of_a_0: pin 14 from bitloop+1 to do_zero = 400 ns +- 150 ns
; .pintiming no_gap: pin 14 from bit+2 to next+2 <= 2.5 us fed          fed: the host is never late
; .pintiming data_valid: pin 0 after write_bit+2 <= 0.9 us              after: from the end of the wait at this place
```

The places are labels, with an offset in instructions. The operators are `=`, `>=` and `<=`; the units `clk`, `tick`, `ns` and `us`. Examples are in `scripts/timing/examples/`.

## How it was checked

Pending.

## Beside another program

The isolation proof ([formal.md](formal.md), `formal/f_join.sv`) compares two copies of the whole chip that differ in what the other engine runs, and shows that the state and the pins of this engine are equal in both. So the bounds that this tool computes for a program alone also hold beside any other program, if:

1. the program does not read the shared interrupt flags (`IRQ`, `WAIT IRQ`, `JMP IRQ_SET`), neither from its memory nor through an injected instruction;
2. neither engine sends its received words to the other (`RX_DEST` is 15 for both), and the shared-memory rings of the two do not overlap;
3. the other program does not drive this program's pins or P13 to P15, and this program does not read a pin that the other one drives;
4. the host reads no received words of the other engine through `RX_POP` frames, and whether the other engine has an output ring is the same in both cases;
5. the program does not jump to words that were never loaded.

Traffic between the host and the other engine takes time on the same SPI bus, so words for this program can come later. This concerns only the gaps that are open because of the host. The proof is about the RTL and the bounds come from the Python model, which tests tie to the RTL, so the combined statement is tested, not proved.

## Limits

- All times are on the chip's side of the output flip-flop. Pad delay is not included.
- The start of a program is analysed for an engine after reset. After a restart the pins and registers keep their old values; the comparison with the tests covers those starts, the table does not.
- When inputs are sampled is not reported.
- Instructions that the host injects while a program runs are not covered.
- The table uses the values in each file. Other `.define` values need another run (`-D NAME=VALUE`).
- A register with too many possible values is treated as "any value". Bounds then stay correct but become wider.
