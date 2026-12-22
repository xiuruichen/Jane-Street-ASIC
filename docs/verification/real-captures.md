# Real devices: recordings replayed into the chip

Most tests in this repository build their own input signal. Even when an outside decoder accepts that signal, it is still our idea of what a device sends. This page describes the tests that remove that weakness: signals recorded from real devices, by people who have nothing to do with this project, are replayed into the pins of the chip model, and the firmware has to read them.

No device was connected to hardware of ours. The recordings are digital logic-analyzer captures, so they contain the real timing and jitter of each device, but no analog effects.

## Results

31 recordings, all in [`test_fw_captures.py`](../../sw/tests/test_fw_captures.py). They run on the cycle-exact model through the pins and the SPI host. All 31 are also replayed on the gate-level netlist of the final layout, which matches the model on every output pin at every clock ([`gate-level.md`](gate-level.md)).

| Recorded device | Program | What the chip read | Checked against |
|---|---|---|---|
| 15 RFID cards, fobs and glass tags (EM4100, EM4102, FK4100) on an RDM630 reader module | `em4100_rx` on one engine, `uart_rx_line` on the other | the right tag number on all 15; 160 good frames, 2 rejected by their parity | the serial output of the commercial reader, which the second engine receives at the same time; also the file name and sigrok (160 frames in total; per card the two counts can differ by one) |
| 21-key NEC remote (Joy-IT), all keys, and one key five times | `ir_nec_rx` | 21 different keys, 30 repeat codes; 5 equal frames | the inverted copy of each byte that NEC sends |
| TV remote (Hama, Matsui code) and ceiling-light remote (extended NEC) | `ir_nec_rx` | every frame and repeat code | sigrok `ir_nec` |
| Philips-code video remote (RC-5), 3 keys held down | `ir_rc5_rx` | 17 frames per key | sigrok `ir_rc5` |
| Sony-code remote control (SIRC, 20 bits), two recordings | `ir_sirc_rx` | every frame with a visible beginning: 4 in one recording, 2 in the other (the second one is cut short by the end of the recording). A third frame there is not read, because the recording starts in the middle of its start burst | pulse widths measured on the recording |
| Microchip MCP2515 CAN board, 125 kbit/s, standard and extended frames | `can_rx` | 8 frames | sigrok `can` (identifier, data, CRC-15) |
| CAN bus of a boat (NMEA 2000): GPS receiver and fuel-flow sensor, 250 kbit/s | `can_rx` | 108 of 113 frames with a correct CRC-15 | an offline decode of the recorded edges |
| PC keyboard (PS/2), six keys, two recordings: keys overlapping, and a PC that stops the keyboard after every byte | `ps2_host_rx` | 18 of 18 bytes in both | parity, stop bits, and the published scan codes: each key goes down once and comes up once |
| USB-DMX adapter and a lighting desk (DMX512) | `dmx512_rx` | the first whole packet, 513 slots each | sigrok `uart` at 250 kbit/s: all 513 bytes equal |

**Where sigrok is not the reference.** The sigrok version that we use misreads three kinds of recording here: the Joy-IT remote, whose timing is far from nominal, the keyboard with overlapping keys, and both DMX files with its DMX512 decoder. The table names the check that we used instead.

**The five boat frames.** The bus was recorded at only two samples per bit, so each edge can be wrong by half a bit. Four of the 113 frames cannot be decoded from the recording by our offline decoder either. The chip loses one more. It reports no frame that is not there.

## What the recordings found

Three bugs, in two programs. The synthetic tests of both programs all passed, and had been replayed on the gates.

1. **The polarity was the other way round.** Our RFID program took a rising edge in the middle of a bit as a 1. The RDM630 module does the opposite, which is also sigrok's default, and not one card could be read. Our tests had set sigrok to our polarity instead of asking why it differed. The program now has an `INVERT` setting. It costs no instructions, because it only swaps two jump targets when the program is assembled.
2. **Every second frame was lost.** A card repeats its number without a pause. After each frame our program searched for the bit phase from the beginning, and missed the next header while it did. The tests never noticed, because they asked for one correct frame. The program now stays in lock. That took no instruction either, only a different `.wrap_target`, and the good frames went from 82 to 160.
3. **A busy PC looked like a broken keyboard.** A PC may hold the PS/2 clock low after a byte to stop the keyboard. In the recording it does so less than 1 us after the last clock pulse, and for about 0.5 ms. Our receiver waited for the end of that pulse, ran into its own 0.5 ms watchdog, and threw away 10 of the 18 bytes. It now delivers the byte as soon as it has sampled the stop bit. The program became 3 instructions shorter.

The recordings also made us attack the RFID program harder, with cards pulled away in the middle of a frame. That showed a fourth bug: the host reads two words per frame, and an interrupted frame could leave one word behind, so every later pair was misaligned. The program now fills up an interrupted frame, the parity check rejects it, and the pairs stay pairs. This took 5 instructions.

No change touched the hardware. This is the case the architecture is built for: the device in the field differs from the document, and the fix is a new program.

## How it works

- **Source.** The recordings come from the [sigrok-dumps](https://github.com/sigrokproject/sigrok-dumps) collection at commit `0ad13477abc959d37fc9a5acbd23901c371c9c76`. Its README releases the files into the public domain unless noted otherwise. We thank the people who recorded and shared them.
- **Extraction.** [`scripts/captures.py`](../../scripts/captures.py) turns each file into a list of edges in `sw/tests/captures/`. Each list names its source file and SHA-256. Two things may be changed, and both are recorded in the list: idle time longer than a limit is shortened to that limit, and the DMX recordings are cut to 60 ms. `--check` repeats the extraction and compares.
- **Time scale.** The model runs with a slower chip clock, and each program gets the divider that keeps its real tick length. The signal keeps its real timing in seconds.
- **Selection.** Only programs that listen can be tested this way. The collection has more recordings that would fit; we did not run them all. Every recording that we did run is in the table, whatever the result. The collection also has a Wiegand recording in a 36-bit format; our receiver handles the 26-bit format, so we left it out.

To repeat the extraction (needs sigrok-cli):

```
git clone https://github.com/sigrokproject/sigrok-dumps ~/sigrok-dumps
git -C ~/sigrok-dumps checkout 0ad13477abc959d37fc9a5acbd23901c371c9c76
python3 scripts/captures.py ~/sigrok-dumps --check
```
