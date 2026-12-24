# mrf24j40 judge notes

## Sources

- Device: Microchip DS39776C, `~/blind-refs/specs/mrf24j40.pdf`, from the web archive copy of http://ww1.microchip.com/downloads/en/DeviceDoc/39776C.pdf. Frames from Figures 2-7 to 2-10 (p. 14, 15) and timing from Table 5-5 (p. 143), all read from the rendered pages. SPI mode from section 2.13 (p. 12).
- Registers used: SADRL 03h, RXFLUSH 0Dh, TXNCON 1Bh, INTSTAT 31h, RFCON0 200h, transmit FIFO 000h to 07Fh, receive FIFO 300h to 38Fh.
- Readback: sigrok `spi` and `mrf24j40` from libsigrokdecode 0.5.3, used as the oracle only.

## Device model

- SDO sends the eight data bits of a read after the falling edges of SCK and is low otherwise (Figures 2-7 and 2-9; note in section 2.13).
- INTSTAT clears when it is read (note in section 3.11.4).
- Table 5-5 lists parameters 80 and 82 (SDO valid after SCK and after CS) with 50 ns in the "Min" column. They are delays of the device, so the model uses 50 ns as the time after which SDO is valid: three clocks.
- The packet in the receive FIFO is random bytes, there from the start. The three FIFO addresses in the test are also random. A real host would read and write a packet in order. This does not change the serial interface.

## Limits

Table 5-5, rounded up to whole clocks: parameter 70 3, 71 3, 72 3, 74 2, 83 3. The table gives no SDI set-up time and no CS high time, so the judge has none, except that SDI may not change in the same clock as the rising edge.

Exactly 16 or 24 pulses per frame is from Figures 2-7 to 2-10. SDI is not checked in the bits the figures mark with X.

## Decoder

No restriction. The decoder's packet lines (`TX frame`, `RX frame`) are also compared: it collects the bytes written to the transmit FIFO until TXNCON starts the transmission, and the bytes read from the receive FIFO until RXFLUSH.

## Selftest

`python judge.py` accepts the normal waveform, the legal minimums, both limits of the SDI change, high level in the X bits and a 30 kHz clock, and rejects 18 planted faults. The decoder alone tells an inverted bit in a transmit FIFO byte. `python judge.py --seeds` accepts 20 random draws.
