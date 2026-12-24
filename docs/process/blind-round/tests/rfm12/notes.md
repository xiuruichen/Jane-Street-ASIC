# rfm12 judge notes

## Sources

- Device: HopeRF RFM12 datasheet, `~/blind-refs/specs/rfm12.pdf`, from the web archive copy of http://www.hoperf.com/upload/rf/RFM12.pdf. Timing table p. 11, FIFO read p. 18, status read p. 22, FIFO clock limit p. 24, all read from the rendered pages. The command words and power-on values are from p. 12 to 22.
- Bit order: p. 11 ("All data are sent MSB first"). Second source: the figures on p. 18 and 22.
- Readback: sigrok `spi` and `rfm12` from libsigrokdecode 0.5.3, used as the oracle only.

## Device model

- SDO follows p. 18 and 22: in a status read the 16 status bits, in a FIFO read the FIFO bit eight times and then the byte, in every other command the FIFO bit.
- Power-on status 4200h: POR and FFEM. POR clears after a status read. The other status bits come from the radio signal and are drawn at random after the receiver is on.
- The two received bytes are in the FIFO as soon as the receiver, the FIFO and the FIFO fill are on. A real module needs time to receive them. This is a simplification. It does not change the serial interface.
- The table on p. 11 heads tOD (10 ns) with "Minimum value". It is a delay of the module, so the model uses it as the time after which SDO is valid: one clock.

## Limits

p. 11, rounded up to whole clocks: tCH 2, tCL 2, tSS 1, tSH 1, tSHI 2, tDS 1, tDH 1. p. 24: SCK period 24 in a FIFO read, with the 10 MHz crystal.

SCK low when nSEL falls and rises is from the figures on p. 11, 18 and 22. Exactly 16 clocks per frame is a choice: p. 22 allows more clocks after a status read, to read the FIFO in the same frame.

## Restrictions that come from the decoder

- The frequency command (Axxxh) and the synchron pattern command are not in the test. The decoder has a programming error in both (`cmd[2]` of a two-byte command, and an undefined name) and stops there. The test sends other commands instead.
- The status word during a status read is sent as 0000h. The datasheet needs only the first bit to be 0.
- The decoder does not print the value of the five frequency offset bits. The judge checks them in the value that transact returns.
- The decoder prints four of the five battery threshold bits, so bit 4 of that command is always 0.

## Selftest

`python judge.py` accepts the normal waveform, the legal minimums, both limits of the SDI change and a 30 kHz clock, and rejects 17 planted faults. The decoder alone tells an inverted bit in the transmit register. `python judge.py --seeds` accepts 20 random draws.
