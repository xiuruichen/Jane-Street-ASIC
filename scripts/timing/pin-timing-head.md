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

All numbers are from the `timing` workflow, [run 51894359053](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51894359053) on commit `0aa61ec`.

**Recorded pins against the bounds.** The software test suite (2,484 tests) ran on the Python model, not on the RTL, with a recorder that notes every pin event and the instruction behind it. Every recorded gap must lie inside the static bounds for its two instructions, and no pin may change without an event that the tool predicts.

| | |
|---|---:|
| Engine ticks recorded | 74,962,886 |
| Gaps between events on any pin | 1,228,809 |
| of these with a static maximum; for the rest only the minimum can be checked | 1,190,096 |
| Gaps on each single pin | 1,555,015 |
| Times from the end of a wait to the next event on any pin | 104,909 |
| Outside the bounds | 0 |

- All 94 programs that have pin events took part, some with few gaps (`hdlc_tx` and `midi_tx` with 4 each). The other 33 have no pin events or only line-coder bits, which are not compared.
- 14,015 of the gaps come from small programs inside the tests that are not firmware files. Eight of those jump to a computed address; the tool reports them as not handled, and their 8 gaps are not compared.
- Another 1,020,545 ticks (1.3 % of all) are not analysed: the engine is stopped, the host injects an instruction, or the program was not started at address 0.
- One test is left out because it puts a wrong rule into the model on purpose.

**How tight the bounds are.** The recordings hold 5,544 different pairs of events. The static minimum was reached in 5,159 of them (93 %), and the static maximum in 4,906 of the 5,131 that have one (96 %). With every bound moved inwards by one clock, the same comparison reports 26,738 violations.

**Random programs.** 150 random programs with branches, waits, timeouts and queue traffic run against the bounds, 49 of them a second time after a restart from another program. All 27,302 gaps on any pin were compared, 23,420 of them against a maximum as well, and none is outside.

**Planted errors.** An unbalanced branch, one tick longer or shorter, is reported. A wrong divider is reported in all three examples. In six programs every delay was changed by one tick: 283 of 307 changes alter the report. The other 24 move no pin; the test lists them.

**Faults this found in the tool.** The first comparison stopped on a jump address above 255, which wraps in the chip. The next one had a single violation: after a restart with other side-set pins, the old program's side-set value still holds a pin until the first new side-set. Both are fixed and have their own tests. No timing fault was found in the firmware.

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
