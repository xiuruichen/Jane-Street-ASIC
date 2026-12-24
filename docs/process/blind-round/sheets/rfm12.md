# Protocol sheet: RFM12 radio module, controller side of the serial control interface

## Spec
HopeRF RFM12 Universal ISM Band FSK Transceiver datasheet: control interface and timing table p. 11, control commands p. 12 to 22, receiver FIFO read p. 18 and 24, status read p. 22.
http://www.hoperf.com/upload/rf/RFM12.pdf (copy in the web archive, 2018)

## Chip role
The chip is the controller (the microcontroller of the datasheet). The bench models one RFM12 that was powered up long before the run and has not been read since.

## Pins (chip side)
- P0: nSEL, output, active low.
- P1: SCK, output, idle low.
- P2: SDI, output, data to the module.
- P3: SDO, input, data from the module. The chip must never drive it. It is low while nSEL is high.

Drive P0, P1 and P2 from setup() on. nSEL is high and SCK is low when setup() returns.

## Polarity and bit order
- Every transaction is one frame: nSEL falls, exactly 16 SCK pulses, nSEL rises. SCK is low when nSEL falls and when it rises.
- Most significant bit first (bit 15), in both directions.
- The module takes SDI on the rising edge of SCK.
- The module puts its first bit on SDO when nSEL falls and each later bit after a falling edge of SCK. Bit 15 is therefore ready before the first rising edge. Take each bit while SCK is high, or just before SCK rises.

## Rate
Any SCK rate within the limits below. During a FIFO read SCK may not be faster than 2.5 MHz (a quarter of the 10 MHz crystal).

## Timing (measured at the pins; 1 clock is 16.67 ns at 60 MHz)
- SCK high (tCH) and SCK low (tCL): at least 25 ns (2 clocks) each.
- nSEL falling to the first SCK rising edge (tSS): at least 10 ns (1 clock).
- Last SCK falling edge to nSEL rising (tSH): at least 10 ns (1 clock).
- nSEL high between two frames (tSHI): at least 25 ns (2 clocks).
- SDI set-up before SCK rises (tDS) and hold after it (tDH): at least 5 ns each. SDI must not change in the same clock as a rising SCK edge.
- FIFO read: at least 400 ns (24 clocks) from one rising SCK edge to the next.
- SDO is valid 10 ns (1 clock) after nSEL falls or SCK falls (tOD).

## Transactions
`transact` takes one dict per transaction:
- `{"op": "write", "word": W}`: send the 16-bit command W. The words are ordinary settings of the module: configuration, clock output and battery threshold, receiver on, FIFO mode, transmitter on, transmit register.
- `{"op": "status"}`: status read. Send 0000h and read 16 bits.
- `{"op": "fifo_read"}`: receiver FIFO read. Send B000h. The module answers the received byte in the last 8 bits, bit 7 first. In the first 8 bits SDO shows whether the FIFO has reached its level.

The test sends eleven, in this order: status, four writes, status, two FIFO reads, status, two writes. The bytes in the FIFO, most status bits and many bits of the written words are chosen at random. When a FIFO read is asked for, the module has a byte ready.

## transact and waits
- `status` returns the 16 bits read, as one int. The first bit read is bit 15.
- `fifo_read` returns the received byte, as one int from 0 to 255.
- `write`: the return value is ignored.

## Allowed gaps
nSEL may stay high for any time between frames. Inside a frame SCK may stay low or high for any time.

## Run
The bench runs for at most 3000000 clocks (50 ms). The run ends 2000 clocks after the last transact returns. nSEL must be high at the end.
