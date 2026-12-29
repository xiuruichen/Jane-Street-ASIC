# Try a new protocol

This folder holds a protocol that we made up: a 16-bit sync word, 1 to 200 data bytes and a CRC-8, sent in Manchester code on one wire. The chip has no hardware made for it. The program is 19 instructions long.

From the root of the repository:

```sh
pip install -e "sw[dev]"
python examples/new-protocol/run.py                          # the clock-exact model
python examples/new-protocol/run.py --rtl /tmp/lyrebird-rtl  # the RTL as well; needs Linux and Verilator
```

`run.py` assembles [`example.pasm`](example.pasm), loads it through the chip's SPI pins, queues the data and starts the engine. A receiver in the same file, written from the protocol and not from the program, then decodes the wire. The waveform is saved as `new-protocol.vcd`.

## Change it

Make the change in every column of its row, then run the same command again. The RTL does not change.

| Change | In `example.pasm` | In `run.py` |
|---|---|---|
| Sync word | `SYNC` | `SYNC` |
| Bit rate, for example 5 Mbit/s | `BAUD 5000000` | `BIT = 60_000_000 / 5_000_000` |
| Opposite Manchester polarity | `mode=manch_inv` in the `cfg coder_tx` line | `ONE_IS = (1, 0)` |
| Another CRC-8 | nothing | `CRC_POLY, CRC_INIT` |
| Other data | nothing | `--data "any text"` |

If you change only one side of the first three rows, the receiver reports `FAIL`. A [CI test](../../sw/tests/test_example_new_protocol.py) makes these edits, on both sides and on one side.

## Write your own

- Instructions: [`docs/isa.md`](../../docs/isa.md). Assembler syntax: [`docs/pasm.md`](../../docs/pasm.md). Loading it from a real host: [`docs/host.md`](../../docs/host.md).
- 127 program files, variants included: [`sw/firmware/`](../../sw/firmware).
- Without installing anything: the [playground](https://xiuruichen.github.io/Jane-Street-ASIC/playground.html) assembles and runs a program in the browser. It has no field for the CRC polynomial, which the host sets in `run.py` here.
