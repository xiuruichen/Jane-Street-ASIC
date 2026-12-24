# pca9571 judge notes

## Sources

- Device: NXP PCA9571 datasheet, Rev. 2, 21 September 2018, `~/blind-refs/specs/pca9571.pdf` (from the web archive copy of https://www.nxp.com/docs/en/data-sheet/PCA9571.pdf). Address 7.1 and Fig. 4, write 8.2 and Fig. 10, read 8.3 and Fig. 11, Table 6 on p. 16 (read from the rendered page).
- Bit order and conditions: Fig. 10 and 11 of the datasheet (P7 first); second source UM10204, section 3.1.
- Readback: sigrok `i2c` and `pca9571` from libsigrokdecode 0.5.3, used as the oracle only.

## Device model

- One output register, written after each data byte is acknowledged, read back as the state of the port. A read ends when the master does not acknowledge.
- SDA of the device changes 0.45 us after SCL falls, the latest the datasheet allows, so a chip that samples early in the bit reads the previous bit.
- The register holds 5Ch before the run. This is a choice. It stands for a port that was set earlier, so the first read cannot be answered without reading the bus.
- Software reset, general call and device ID are not used: the decoder does not read them, and the sheet does not ask for them.

## Limits

All from Table 6, 1 MHz column, rounded up to whole clocks: fSCL 60, tLOW 30, tHIGH 16, tHD;STA, tSU;STA and tSU;STO 16, tBUF 30, tSU;DAT 3, tHD;DAT 0. The 1 MHz column is the loosest one, so it is applied at every rate. Rise and fall times are analogue and not checked.

SCL may be driven high by the chip. UM10204 section 3.1.1 allows this for a single master when no device stretches the clock.

## Restrictions that come from the decoder

None. Its bit order, address and data format agree with the datasheet. It reads back every data byte written and read, in seven transactions with five random values.

## Selftest

`python judge.py` accepts the normal waveform, the legal minimums and a 20 kHz bus, and rejects 17 planted faults, one of them a chip that samples SDA too early. The decoder alone tells two bytes apart that differ in one bit. `python judge.py --seeds` accepts 20 random draws.
