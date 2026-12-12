# Protocol firmware

Each program runs on the cycle-accurate `Chip` model at 60 MHz with two engines. The tests load and start it over `SpiHost`, move data through DMEM rings, and exercise the external pins. Firmware lives in `sw/firmware/` and the tests are `sw/tests/test_fw_*.py`. Python peers, the reference decoders in `sw/polyglot/refdec.py`, sigrok VCD decoders and Scapy provide the checks listed below. The results cover the chip model.

Pin map used by the original firmware (logical pins): UART TX P14, UART RX P11, SPI controller SCK/MOSI/CS = P0/P1/P2 and MISO P8, SPI target MOSI/SCK/CS = P8/P9/P10 and MISO P13, I2C controller SCL/SDA = P0/P1, 1-Wire DQ = P0, WS2812 DIN = P14.

| Protocol | Firmware | Engines | Instr. (of 256) | Rates / modes verified | Oracle | Result |
|---|---|---|---|---|---|---|
| UART TX 8N1 | `uart_tx_line.pasm` | 1 | 16 | 9600 (slow test), 115200, 1M, 3M baud; 256 random bytes at 1M/3M and in the slow sweep, 48 at 115200 | in-repo decoder + sigrok `uart` | pass |
| UART TX 8E1, 7N2 | same file, `.define` variants | 1 | 16 | 115200, 1M; parity from the CRC unit | in-repo + sigrok `uart` (parity, stop bits) | pass |
| UART RX 8N1 | `uart_rx_line.pasm` | 1 | 29 | 9600 (slow), 115200, 1M, 3M, 256 bytes at 9600/115200/1M/3M; baud mismatch swept -5 % to +5 % in 0.5 % steps at 115200 and 1M (64 bytes each, all pass; edges -5.0/+5.5 % at 1M, -5.5/+5.5 % at 115200); gaps between frames; framing error; break | sigrok `uart` on the stimulus, exact word check | pass |
| UART RX 8E1, 7N2 | same file | 1 | 29 | 115200, 1M | word check (parity and stop bits in the word) | pass |
| SPI controller | `spi_ctrl.pasm` | 1 | 22 | modes 0-3, 8 and 32 bit, MSB and LSB first at clk/4 and clk/8; mode 0 and 3 at clk/16, 1 MHz, 100 kHz | Python SPI target + sigrok `spi` (5 configs) | pass |
| SPI target | `spi_target.pasm` | 1 | 13 | modes 0 and 3, 8 and 32 bit, MSB/LSB, master at clk/8, clk/12, 1 MHz; CS spacing and CS-abort behaviour pinned | Python SPI master + sigrok `spi` | pass |
| I2C controller | `i2c_ctrl.pasm` | 1 | 77 | 100 kHz and 400 kHz; write, read, repeated START, NACK address/data, clock stretching (100k, 400k, after the address byte only), stretch timeout; UM10204 timing measured from the pin trace | Python target + sigrok `i2c` (data, ACK/NACK) | pass |
| I2C target | `i2c_target.pasm` | 1 | 70 | 100 and 400 kHz; 7-bit address match, wrong-address NACK, write, read, repeated START and empty TX | Open-drain bus paired with the controller firmware | pass |
| 1-Wire controller | `onewire_ctrl.pasm` | 1 | 89 | standard speed: reset/presence, write/read byte and bit, READ ROM with the on-chip CRC unit (bank A = CRC8_MAXIM, CRC_STATUS via CRC_OK; good and corrupted ROMs), slot timing from the trace | Python slave + sigrok `onewire_link` | pass |
| WS2812 TX | `ws2812_tx.pasm` | 1 | 4 | 800 kHz, GRB 24 bit; T0H/T0L/T1H/T1L within datasheet +-150 ns; latch gap >= 280 us (WS2812B) | sigrok `rgb_led_ws281x` + timing check | pass |
| PS/2 receive | `ps2_rx.pasm` | 1 | 25 | 10–16.7 kHz keyboard-to-host framing, odd parity, bad stop bit and incomplete clock recovery | PS/2 pin stimulus | pass |
| USB low-speed EP0 | `usb_ls_ep0.pasm` | 1 | 251 | SETUP ACK, DATA0/DATA1 IN, NAK and STALL, status OUT, address filtering, bus reset and rejection of bad CRCs and short SETUP packets; full enumeration plus HID interrupt IN on a second instance (EP1, defines `USB_ADDR`, `ACK_IRQ`, `RESET_IRQ`, `SENT_IRQ`; `FAST_DIV` 2 for the minimum-divider fallback), see `docs/usb.md` | independent host `usb_host.py` (crccheck, usb_protocol), exact waveform/response interval, sigrok `usb_signalling`, `usb_packet` and `usb_request` | pass |
| 10BASE-T TX | `ethernet_tx.pasm` | 1 | 57 | 10 Mbit/s, minimum frame padding, all tail lengths, 1500-byte MTU, FCS and normal link pulses | Manchester waveform, `binascii.crc32`, Scapy UDP pcap | pass |
| Classical CAN TX | `can_tx.pasm` | 1 | 46 | 500 kbit/s, 11-bit identifier, zero to eight data bytes, arbitration loss and missing ACK | Transceiver peer, destuff and polynomial division | pass |
| JTAG controller | `jtag_ctrl.pasm` | 1 | 18 | 1–16 clocks per command, reset, 32-bit IDCODE scan and TDI at 3.75 MHz in the scan loop | TAP model | pass |
| SWD controller | `swd_ctrl.pasm` | 1 | 79 | line reset and mode select, DP read/write, AP WAIT, one-cycle turnaround, 32-bit data and parity | SWD target stimulus | pass |
| UART RX to I2C write bridge | `uart_i2c_bridge.pasm` + `i2c_ctrl.pasm` | 2 | 46 + 77 | 115200 baud in, 400 kHz out, two packets | sigrok `uart` and `i2c`, target log | pass |
| SPI controller + UART TX concurrently | `spi_ctrl.pasm` + `uart_tx_line.pasm` | 2 | 22 + 16 | SPI clk/4 mode 1 32 bit, UART 1 Mbaud | sigrok `spi` and `uart` | pass |

## Host word formats for the additional firmware

The helpers below live in `polyglot.firmware`. They return words for `SpiHost.tx_push` except for `usb_ep0_address_instruction`, which returns a word for `SpiHost.exec`.

| Firmware | Logical pins | Ring interface |
|---|---|---|
| I2C target | SDA P0, SCL P1 | TX provides reply bytes and RX collects write bytes. Set `ADDRESS` at assembly time. The target returns `0xff` if TX runs empty and leaves SCL to the controller. |
| PS/2 receive | CLK P0, DATA P1 | RX bits 0–7 are data, bit 8 is the received parity, bit 9 is the stop bit, bit 10 indicates a parity error. An interrupted frame is discarded. Both pins require pull-ups. |
| USB low-speed EP0 | D− P0, D+ P1 | Read two little-endian RX words per accepted SETUP. Queue each full reply from `usb_ep0_in_words(payload, data1=...)` or `USB_EP0_STALL` before its IN token. The SPI host handles descriptors, configuration, data toggles and retransmission. The bus host's ACK of an IN packet raises `ACK_IRQ` (default 1). After SET_ADDRESS's status ACK, execute `usb_ep0_address_instruction(address)` while the bus is idle. A bus reset restores address zero and raises `RESET_IRQ` (default 0). The SPI host should reset its transfer state and clear stale queued replies. Requires a D− pull-up. |
| 10BASE-T TX | Differential logic P13/P14 | `ethernet_tx_words(frame)` accepts an untagged MAC frame from destination through payload, supplies minimum padding, and leaves the preamble and FCS to firmware. Fill the TX ring before starting a frame. A full frame needs 380 ring words. An external line driver and magnetics are needed for cable signaling. |
| Classical CAN TX | TXD P0, RXD P8 | `can_tx_words(id, payload)` supplies the stuffed data frame with its CRC. Queue all words before transmission. Firmware reads the transceiver during arbitration and acknowledgment. RX returns 0 for success, 1 for arbitration loss, 2 for missing ACK, or 3 for a bit error. Retries and CAN fault confinement are outside this transmitter. |
| JTAG controller | TMS P0, TDI P1, TCK P2, TDO P8 | `jtag_scan_words(tms, tdi, count)` queues a 1–16 bit segment, LSB first. The RX word contains the matching TDO bits, right-aligned. Chain segments to scan longer registers. |
| SWD controller | SWDIO P0, SWCLK P1 | Use `swd_raw_words(bits, count)` to drive a reset or mode-select sequence and `swd_transfer_words(address, ap=..., write=...)` for transfers. RX returns ACK plus data and parity for an OK read. Validate the received parity with `data.bit_count() & 1`. It uses one turnaround clock and the default data-phase behavior on WAIT/FAULT. |

USB low-speed packet formatting follows USB 2.0 chapters 7–9. The Ethernet test checks differential timing against the nominal Clause 14 signaling intervals at the digital interface. [USB 2.0 specification](https://www.usb.org/document-library/usb-20-specification) · [UNH-IOL Clause 14 test suite](https://www.iol.unh.edu/sites/default/files/testsuites/ethernet/CL14_MAU/10BASE-Te_MAU_Test_Suite_v1.0.pdf)

## Hardware features exercised

| Feature | Where |
|---|---|
| Edge resync (CFG RESYNC) | `uart_rx_line`. `test_rx_resync_is_load_bearing`: 3 Mbaud, 24 bytes, +-2.5 % mismatch, 10 start phases each (0..18 clks, step 2). With resync on every run decodes; with resync off at least 4 of the 20 runs fail. Nothing else is claimed about resync |
| Line coder TX/RX | NRZ and hunting for UART, differential NRZI and stuffing for USB, Manchester for Ethernet TX |
| CRC unit | UART 8E1 parity (1-bit CRC bank), 1-Wire READ ROM (CRC8/MAXIM), USB token/data RX (CRC5/USB and CRC16/USB), USB data TX (CRC16/USB), Ethernet TX (CRC32) |
| WAIT with TMR timeout | `i2c_ctrl` (clock stretch timeout) |
| JTAB | `uart_rx_line` (16-entry start-bit table), `i2c_ctrl` and `onewire_ctrl` (command dispatch) |
| MATCH | I2C target address and USB endpoint/address filtering |
| Side-set | `spi_ctrl` (SCK), `ws2812_tx` (DIN) |
| Hardware wrap (v1.2) | all programs with a main loop: `uart_*`, `spi_*`, `i2c_ctrl`, `onewire_ctrl`, `ws2812_tx` |
| Open drain via PINDIRS | `i2c_ctrl`, `onewire_ctrl` |
| Fractional divider | 115200 baud, 400 kHz I2C (7.5 clks/tick), WS2812 (7.5 clks/tick) |
| Chaining (`rx_dest`) and rings | the UART to I2C bridge; every test streams through TX/RX rings |

## Limits worth knowing

- **SPI controller** samples MISO one SCK period late, so it works at clk/4 despite the 3-clk input path.
- **SPI target**: master SCK up to clk/8. This is an ISA limit: the bit loop is 5 instructions (wait, out, wait, in, jmp), the two input sync flops cost 2 clks and the output register 1 more, so MISO is valid 3 clks after the SCK edge; a half period under 4 clks samples the previous bit. The host aligns the words (MSB first: TX word `<< (32-FRAME)`; LSB first: RX word `>> (32-FRAME)`), so the engine has no alignment code (13 instructions). Spacing, pinned by `test_min_cs_spacing_boundary`: the next CS fall must be at least 4 clks after the last rising SCK edge of the previous frame (the CS rise itself is >= 1 clk high); CS low to the first SCK edge >= 5 clks in mode 0. A CS abort in mid frame is not detected (`jmp_pin` is not used, see the firmware header): it costs that frame and the next one, then the target is aligned again (`test_cs_abort_costs_two_frames_then_resyncs`).
- **I2C controller**: 100 kHz uses TLOW/THIGH = 11/9 ticks of 500 ns, 400 kHz uses 12/8 ticks of 125 ns. Measured from the pin trace at 60 MHz (minimum over a transaction with repeated START and a second transaction, spec minimum in brackets, NXP UM10204): 400 kHz tLOW 1500 ns [1300], tHIGH 1000 [600], tSU;STA 1250 [600], tHD;STA 1117 [600], tSU;STO 1000 [600], tBUF 4750 [1300], period 2500 ns; 100 kHz tLOW 5500 [4700], tHIGH 4500 [4000], tSU;STA 5500 [4700], tHD;STA 5000 [4000], tSU;STO 4500 [4000], tBUF 18500 [4700]. SDA never changes while SCL is high except for START and STOP, and neither line is ever driven push-pull high (bus model flags it).
- **UART RX**: tolerance measured with a sweep, see the table row; the specified tolerance is +-4 % (1 % margin to the measured band). A framing error shows as a clear stop bit in the word and the next frame is decoded normally. A break is read as consecutive all-zero words with a clear stop bit; after a break the line needs >= 9 idle bits before the next frame.
- **UART TX** leaves `line_unf` set (sticky, harmless) whenever it idles between frames.
- **1-Wire**: write-0 low 61 us then about 10 us recovery (slot about 73 us); read slots low 6 us, sample about 12 us after the falling edge (limit 15 us), checked with devices that release the line at 4 us and hold it to 14 us.
- **WS2812**: latch needs the line low for at least 280 us (WS2812B datasheet); the original WS2812 needed 50 us.
- `.include` is not part of pasm; no firmware needs it.


# Protocol breadth (P10)

Counting rule: one program is one `.pasm` file with its own test and an independent oracle; baud or format variants of one file (the UART `.define` formats above) are not counted. **Total: 40 programs** = 8 P9 files (uart_tx_line, uart_rx_line, spi_ctrl, spi_target, i2c_ctrl, onewire_ctrl, ws2812_tx, uart_i2c_bridge) + 7 from the P9 follow-up PR (can_tx, ethernet_tx, usb_ls_ep0, i2c_target, ps2_rx, jtag_ctrl, swd_ctrl) + the 25 rows below. The older software-UART files `uart_tx.pasm` and `uart_rx.pasm` are not counted. Every firmware has a header with its instruction count, engine and pin use, timing limits, oracle and spec; `sw/tests/test_fw_catalog.py` checks that the stated instruction count equals the assembled size. All programs run on the cycle-exact `Chip` model at f_clk = 60 MHz, N = 2 (each uses one engine unless a row says otherwise).

Oracle classes: **sigrok** = a sigrok-cli protocol decoder on the recorded pins (the strongest, independent of this repo); **3rd-party** = a third-party Python library (scapy, crcmod); **self-oracle** = a hand-written reference model from the public spec in `sw/tests/fw_models.py` (marked as such, weakest). For receivers the stimulus is validated by the oracle and the firmware output must equal it.

Time scaling: sim speed is about 60 k clks/s, so long frames (NEC 108 ms, RC-5 25 ms) run with a divider scaled by the `FCLK` define (same instruction stream) and the VCD time base scaled by the same factor, so sigrok sees the real protocol timing.

| # | Protocol | Firmware | Instr. | Engines | Oracle | Rates / modes tested | Spec |
|---|---|---|---|---|---|---|---|
| 1 | IR NEC TX (38 kHz carrier) | `ir_nec_tx.pasm` | 31 | 1 | sigrok `ir_nec` (cd_freq 38000) | 3 frames, scaled time | NEC IR protocol |
| 2 | IR NEC RX (demodulated) | `ir_nec_rx.pasm` | 22 | 1 | sigrok `ir_nec` on the stimulus + word check | normal, repeat codes, +-20 % timing | NEC IR protocol |
| 3 | IR RC-5 TX (Manchester) | `ir_rc5_tx.pasm` | 4 | 1 | sigrok `ir_rc5` | address/command/toggle, scaled time | Philips RC-5 |
| 4 | PS/2 device TX | `ps2_device_tx.pasm` | 62 | 1 | sigrok `ps2` + 10-16.7 kHz / 30-50 us timing check | 7 bytes incl. 0x00, 0xFF | PS/2 (Chapweske) |
| 5 | PS/2 host receive (checks parity/stop, watchdog) | `ps2_host_rx.pasm` | 98 | 1 | sigrok `ps2` on the stimulus (one frame per run, see limits) + word check | 5 bytes, bad parity, bad stop, stuck-clock abort | PS/2 (Chapweske) |
| 6 | PS/2 host to device (request-to-send, ACK) | `ps2_host_tx.pasm` | 77 | 1 | self-oracle: Python device model (`Ps2DeviceModel`) from the Chapweske spec | clock 16.7 / 12.5 / 10 kHz, no-device timeout | PS/2 (Chapweske) |
| 7 | DMX512 TX (break, MAB, start code) | `dmx512_tx.pasm` | 20 | 1 | sigrok `dmx512` + break/MAB timing check | 3 packets, 120-slot packet; break >= 92 us, MAB >= 12 us asserted | ANSI E1.11-2008 |
| 8 | MIDI TX with running status | `midi_tx.pasm` | 32 | 1 | sigrok `uart` (31250) + `midi` decoder, expected wire bytes from the MIDI 1.0 running-status rules | channel, program change, real-time, system common | MIDI 1.0 |
| 9 | LIN 2.x master (break, sync, PID parity, checksum) | `lin_master.pasm` | 87 | 1 | sigrok `uart` + `lin` (versions 1 and 2) + spec PID table | classic and enhanced checksum, 11 IDs | LIN 2.1 |
| 10 | Wiegand-26 TX (parity from the CRC unit) | `wiegand_tx.pasm` | 35 | 1 | sigrok `wiegand` + pulse-train reference | 4 cards, both parity bits (banks A even, B odd) | SIA AC-01 26-bit |
| 11 | DALI forward frame TX (Manchester) | `dali_tx.pasm` | 11 | 1 | sigrok `dali` (addresses, commands) | 3 frames | IEC 62386-101 |
| 12 | Servo / PWM (50 Hz, width from host) | `pwm_servo.pasm` | 12 | 1 | sigrok `pwm` (duty, period) + period check | 1000/2000/1500 us, width held | RC servo PWM |
| 13 | Stepper STEP/DIR with acceleration ramp | `stepper_stepdir.pasm` | 34 | 1 | sigrok `stepper_motor` (position) + step/ramp reference | 30 fwd, 20 rev, 1 step, ramp 2000 to 400 us | STEP/DIR drivers |
| 14 | Quadrature encoder generator | `quadrature_gen.pasm` | 18 | 1 | sigrok `graycode` (counts) + Gray-code reference | forward and reverse cycles | A/B quadrature |
| 15 | I2S transmitter, 16-bit stereo | `i2s_tx.pasm` | 12 | 1 | sigrok `i2s` (left/right samples) | 4 stereo samples, 48.000 kHz sample rate asserted at 60 MHz | Philips I2S bus spec |
| 16 | APA102 / SK9822 LED strip | `apa102_tx.pasm` | 34 | 1 | sigrok `spi` byte stream + self-written APA102 frame check (self-oracle for APA102 semantics; `rgb_led_spi` is WS2801 only) | 3 LEDs, 5 MHz | APA102 datasheet |
| 17 | MAX7219 display driver | `max7219_display.pasm` | 50 | 1 | sigrok `spi` + `max7219` | init plus 3 digit writes, 5 MHz | MAX7219 datasheet |
| 18 | Modbus RTU master (CRC-16/MODBUS on CRC unit) | `modbus_rtu_master.pasm` | 34 | 1 | crcmod + UART reference; sigrok `uart` + `modbus` (2 frames, CRC correct, no errors) | 3 frames, 9600 and 19200 baud, silence >= 3.5 characters | Modbus over serial line V1.02 |
| 19 | SK6812 RGBW LED strip | `sk6812_rgbw_tx.pasm` | 4 | 1 | self-oracle: pulse-width decoder (sigrok `rgb_led_ws281x` has no RGBW mode) | 6 LEDs; T0H 0.3, T1H 0.6, T0L 0.9, T1L 0.6 us nominal, +-0.15 us asserted | SK6812 RGBW datasheet |
| 20 | MDIO clause 22 management write | `mdio_mgmt_write.pasm` | 16 | 1 | sigrok `mdio` (PHY, register, data) | 3 writes, 2.5 MHz | IEEE 802.3 cl. 22 |
| 21 | HDLC framer (flags, stuffing, FCS-16) | `hdlc_tx.pasm` | 32 | 1 | crcmod CRC-16/X-25 + bit-level deframer (self-oracle for framing) | 5 frames incl. stuffing runs, 64 kbit/s | ISO/IEC 13239 |
| 22 | DShot600 throttle frame | `dshot600_tx.pasm` | 24 | 1 | self-oracle: pulse-width decoder + nibble-XOR CRC (no sigrok decoder) | 5 frames, 600 kbit/s | Betaflight DShot notes |
| 23 | SPI NOR flash command sender | `spiflash_cmd.pasm` | 15 | 1 | sigrok `spi` + `spiflash` (command, address, data) | 6 commands, 5 MHz | JEDEC SPI NOR (W25Q-class) |
| 24 | HD44780 character LCD, 4-bit | `hd44780_4bit.pasm` | 102 | 1 | sigrok `parallel` bus capture + self-written HD44780 nibble/byte check (self-oracle for command semantics) | init plus 5 bytes at 60 MHz; power-on 42 ms, 4.3 ms and 120 us delays and per-byte wait asserted | Hitachi HD44780U datasheet |
| 25 | SENT (SAE J2716) fast-channel frames | `sent_tx.pasm` | 24 | 1 | self-oracle: falling-edge interval decoder and bit-serial CRC-4 (CRC convention from the spec text, unchecked against a third-party implementation) | 4 frames, 3 us tick scaled | SAE J2716 |
| 26 | Wiegand-26 receiver (parity on the CRC unit) | `wiegand_rx.pasm` | 47 | 1 | sigrok `wiegand` on the stimulus + Python pulse-train words | good cards, bad P1, bad P2, short frame; 20 us / 200 us and 50 us / 400 us and 100 us / 1 ms at 60 MHz | SIA AC-01 |
| 27 | SMBus write with PEC (CRC-8 on the CRC unit, chained to `i2c_ctrl`) | `smbus_pec_tx.pasm` | 37 | 2 | crcmod CRC-8 + I2C target model + sigrok `i2c` | 1 to 4 data bytes, 100 kHz SCL asserted | SMBus 3.0 |
| 28 | 24Cxx EEPROM page write and random/sequential read (chained to `i2c_ctrl`) | `eeprom24_rw.pasm` | 76 | 2 | I2C target model + sigrok `i2c` | write 3 bytes, read 4 bytes, 16-bit address | Microchip 24LC32A |
| 29 | PDM transmitter (first-order sigma-delta) | `pdm_tx.pasm` | 27 | 1 | self-oracle: independent windowed-average decimator (sigrok has no PDM decoder) | 2.4 MHz clock exact, 48 kHz sample rate, 5 densities, ramp | MEMS microphone PDM format |

## Divider-2 fallback (FB1)

If the chip needs a pipelined instruction fetch, the minimum engine divider becomes 2 clks. Normal builds are unchanged (default dividers, speeds and tests). Programs with a default divider below 2 take a build knob; every other program already runs at a divider of 2 or more. `pytest --div-min=2` clamps every model divider to 2 clks (chips at the real 60 MHz clock only) and `fw_helpers.build` raises the knobs below to 2; `test_fw_div2.py` checks statically that every program meets divider 2 with the knobs raised and that default builds keep divider 1. The sensor servo and stepper tests run on a scaled 1 MHz chip clock (FCLK 1 MHz, tick 1 clk), which the fallback does not touch.

| Program | Build at divider 2 | Limit at divider 2 (divider 1 in brackets) |
|---|---|---|
| `spi_ctrl.pasm` | `TICK=2` | SCK max 10 MHz (clk/6, `HALF=1`, duty 2:1) or 7.5 MHz (clk/8, `HALF=2`); rates from clk/16 down unchanged. 15 MHz (clk/4) cannot run at divider 2: the bit loop is 3 instructions (IN, OUT, JMP), so one bit takes at least 3 ticks = 6 clks |
| `spi_target.pasm` | `DIV=2` | master SCK up to 5 MHz (clk/12, half period >= 6 clks; clk/8 at divider 1); next CS fall >= 12 clks after the last rising SCK (mode 0) or 10 (mode 3) (4 at divider 1); CS low to first SCK edge >= 8 clks in mode 0 (5 at divider 1). Pinned by boundary tests (the 5-instruction loop at 2 clks is 10 clks per bit, the half-period 6 limit comes from the 6-clk path from SCK edge to MISO) |
| `pdm_tx.pasm` | `DIV=2` | PDM clock 1.2 MHz (2.4 MHz) and 24 kHz sample rate (48 kHz); the bit loop is 14 instructions, 28 clks at divider 2, so the 25-clk bit of 2.4 MHz cannot run at divider 2 (cycle count); the fastest PDM clock is 2.14 MHz, and the exact 2.4 MHz source needs divider 1 |
| `eeprom24_rw.pasm`, `smbus_pec_tx.pasm` | `DIV=2` | no timing of their own (they feed `i2c_ctrl`); no change |
| `usb_ls_ep0.pasm` | `FAST_DIV=2` | host gap between a token and its DATA packet >= 58 clks after the token's EOP for SETUP and >= 64 clks for OUT (1.45 and 1.6 bit times; <= 24 clks at divider 1), against the 80-clk (2 bit time) host minimum of USB 2.0 7.1.18.1: 16 to 22 clks of margin at divider 2. The token-tail check reads 4 bits per pass (3 instructions per bit instead of 5), which also speeds up normal mode. The reset threshold stays 10 us (`RESET_TICKS = 600 / FAST_DIV`); the closing J of a reply is held for 2 clks instead of 1. Pinned by `test_usb_ls_min_host_gap_margin` |

All other firmware runs unchanged at divider 2 (the whole firmware suite passes under `--div-min=2`).

## P10 limits and findings

- **Software-path protocols run at about one instruction per bit time.** Pin-banged formats (PS/2 host, LIN checksum, MIDI running status, SENT setup) are limited by that; the line coder gives one bit per tick with no per-bit instructions.
- **CRC unit taps OUT LINE only.** Protocols that need a CRC but not a coder pin (Wiegand parity, DShot, SENT) enable the TX coder on a sink pin (P15) so the CRC sees the data bits. No firmware needed an ISA change for this.
- **CRC presets are limited** (`crc.py`); MODBUS, X-25, DShot nibble-XOR, SENT CRC-4 and the odd-parity bank are host-loaded `CrcConfig` banks (set in the test via the program config). A `.config crc_a=...` with arbitrary parameters would be nicer.
- **HDLC** flags are built from two coded 0 bits and six idle-level 1s, because stuffing cannot be switched off without draining the coder; the CRC init 0xF7EF absorbs the leading flag 0 bit that the tap includes.
- **CAN RX** and any complement-stuffing protocol cannot use the coder (it stuffs after N equal 1s only); the teammate's `can_tx` is software-stuffed.
- **sigrok quirks**: `ps2` decodes only on the 12th falling edge (frames are decoded one at a time), `dmx512` decodes one packet per run, `lin` version 2 uses the classic checksum for IDs 0x3C-0x3F, `rgb_led_spi` is WS2801 (not APA102), `rgb_led_ws281x` has no RGBW mode, and decoders drop the final item when the VCD ends at the last pin change.
- **Missing decoders** (self-oracle used): SENT, DShot, SK6812 RGBW, HDLC framing, Manchester/PS2 host-to-device.

# Protocol breadth (P11)

**Total: 53 programs** (44 after P10 + the 9 rows below, 45 to 53; row 53, `ir_sirc_tx.pasm`, was added after the batch; this line is updated with every P11 batch). Of the 55 `.pasm` files in `sw/firmware`, 53 are counted. The two excluded files are the older software-UART pair `uart_tx.pasm` and `uart_rx.pasm`: they exist for the assembler and SPI end-to-end tests and are covered, as UART, by `uart_tx_line.pasm` and `uart_rx_line.pasm`, which are counted. There are no other variants: every counted file has its own test file entry and an independent oracle. Same counting rule and oracle classes as P10. Every program below has a test at the real 60 MHz clock that asserts the timing numbers stated in its header on the pin trace. Spec numbers are quoted only where the document states them; other numbers are the measured values of the firmware (the header says which).

| # | Protocol | Firmware | Instr. | Engines | Oracle | Rates / modes tested | Spec |
|---|---|---|---|---|---|---|---|
| 45 | UART half-duplex RS-485 with DE control | `uart_rs485_tx.pasm` | 28 | 1 | sigrok `uart` + DE edges vs decoded frame positions | 115200 and 1 Mbaud; DE 2 bit times before the start bit and 1 after the stop bit, asserted | TIA/EIA-485-A (DE timing is a system choice) |
| 46 | SAE J1708 message TX (bus-idle priority, checksum) | `j1708_tx.pasm` | 66 | 1 | sigrok `uart` (9600 8N1) + checksum rule (sum = 0 mod 256) | priority 1, 2, 3 and 8: idle wait 10 + 2 (p - 1) bit times asserted as a lower bound, start within 5 bit times; a low pulse restarts the wait | SAE J1708 |
| 47 | NMEA 0183 sentence framer (XOR checksum) | `nmea_tx.pasm` | 126 | 1 | sigrok `uart` + the published GGA example (`*47`) + an XOR reference | 38400 baud (published example, second sentence), 4800 baud (slow test) | NMEA 0183 v4.11 |
| 48 | IrDA SIR TX (3/16 pulse) | `irda_sir_tx.pasm` | 17 | 1 | self-oracle: pulse train turned back into a UART waveform, decoded by sigrok `uart` (no IrDA decoder exists); pulse widths asserted against the IrDA limits | 115200 (pulse 1.63 us, limits 1.41-2.23 us) and 9600 | IrDA SIR physical layer v1.4 |
| 49 | MCP3008 10-bit ADC read | `mcp3008_adc.pasm` | 25 | 1 | sigrok `spi` (MOSI and MISO bytes) + MCP3008 model written from the data sheet (self-model) | 8 single-ended channels, differential pairs, 1 MHz, CS high gap >= 500 ns asserted | Microchip DS21295 |
| 50 | TLC5620 quad DAC | `tlc5620_dac.pasm` | 17 | 1 | sigrok `tlc5620` (DAC select, gain, value, LDAC) | 4 frames, 500 kHz CLK, data setup 1 us, LOAD/LDAC pulses 2 us asserted | TI TLC5620 (SLAS195) |
| 51 | nRF24L01(+) register and payload transactions | `nrf24l01_xfer.pasm` | 29 | 1 | sigrok `spi` + `nrf24l01` + register-file model (self-model) | R_REGISTER, W_REGISTER (1 and 5 bytes), NOP; 5 MHz; CSN setup and hold >= 2 us asserted | nRF24L01+ product specification v1.0 |
| 52 | SD card SPI-mode init (CMD0/8/55/ACMD41/58) | `sd_spi_init.pasm` | 67 | 1 | sigrok `spi` + `sdcard_spi` + published CRC7 constants (0x95, 0x87) + card model (self-model) | 80 init clocks at 400 kHz, fast switch to 2 MHz, R1 polling with NCR 1 and 7, no-card timeout | SD Physical Layer Simplified Spec v9.00 |
| 53 | Sony SIRC-12 IR TX (demodulated level, no carrier) | `ir_sirc_tx.pasm` | 43 | 1 | independent pulse-width decoder written from the SB-Projects spec (sigrok has no SIRC decoder) | 12-bit frames (7 command + 5 address bits), 45 ms repeat, idle low without data, scaled time and the real 60 MHz clock | Sony SIRC 12-bit (SB-Projects) |

## P11 limits and findings

- **J1708** has no collision detection on the sent bits and starts 2 to 5 bit times after the idle time (loop and set-up latency).
- **NMEA** needs 18 instructions per character at one tick per bit, so characters are 18 bit times apart.
- **sigrok quirks**: `tlc5620` needs `load` and `ldac` as extra channels; `nrf24l01` and `sdcard_spi` stack on `spi` with `cs`.

## P12 breadth batches (rows 54 on)

**Running total: 61 programs** after batch 2 (53 above + rows 55 to 62; this is the single running total, the P11 line above is superseded). `ws2811_tx.pasm` exists with its own test (`test_fw_p11_sensors.py`, sigrok `rgb_led_ws281x`) but is NOT counted: it is the WS2812 encoding at 400 kHz, the same decoder and the same file structure as `ws2812_tx.pasm`, i.e. a rate variant. 64 `.pasm` files in `sw/firmware`, 61 counted (the three excluded: `uart_tx.pasm`, `uart_rx.pasm`, `ws2811_tx.pasm`). Same counting rule: one `.pasm` file, its own test, an independent oracle; the test is `sw/tests/test_fw_p11_sensors.py` and runs at the real 60 MHz clock. "Self-oracle" means a model written from the data sheet inside the test, separate from the firmware. The Python suite runs in CI (`.github/workflows/sw.yaml`, sharded, oracles required).

| # | Protocol | Firmware | Instr. | Engines | Oracle | Rates / modes tested | Spec |
|---|---|---|---|---|---|---|---|
| 55 | TM1637 LED display driver (2-wire, ACK) | `tm1637_display.pasm` | 23 | 1 | self-oracle: TM1637 pin model (START/STOP, bit decoder, ACK driver) | data command 0x40, address 0xC0 + 4 digits, display control 0x88+5; all byte values LSB first; every ACK read back; CLK high 4 us, START hold 4 us, CLK pulses >= 400 ns | Titan Micro TM1637 data sheet |
| 56 | HX711 24-bit ADC read-out | `hx711_read.pasm` | 31 | 1 | self-oracle: HX711 pin model (ready flag, MSB-first shift, gain by pulse count) | 6 values incl. 0x800000, 0xFFFFFF, sign extension; 1, 2, 3 gain pulses; waits for DOUT low; PD_SCK high 3 us (data) / 2 us (gain), < 50 us | Avia HX711 data sheet |
| 57 | PWM input capture (high and low time) | `pwm_capture.pasm` | 13 | 1 | sigrok `pwm` (duty) on the stimulus + programmed times | 10, 50, 75 % at 10 kHz and 1 kHz with changing duty; counts within +-2 us | generic PWM definition |
| 58 | Frequency counter (1 ms gate) | `freq_counter.pasm` | 7 | 1 | sigrok `counter` (rising edges of a 700-edge burst) + programmed frequency | 1, 2.5, 10 MHz (10 MHz needs divider 1; `DIV=2` with `GATE=30000` counts to 5 MHz), 1 kHz, no input | generic edge counting |
| 59 | Classical CAN receiver / bus monitor (listen-only, SOF hard sync, 6-recessive end detection) | `can_rx.pasm` | 12 | 1 | sigrok `can` (identifier, DLC, data, CRC-15 sequence) + independent destuffer and CRC-15 in the test | 5 frames (11-bit ids, 0 to 8 bytes, all-0 and all-1 stuffing worst cases), extended id, unacked frame, back-to-back frames, bit clock +-0.2 % at 500 kbit/s; planted wrong CRC, flipped bit and stuff violation flagged | ISO 11898-1 |
| 60 | AM2302 / DHT22 temperature and humidity reader (single wire, host start pulse, 40-bit response) | `am230x_read.pasm` | 32 | 1 | sigrok `am230x` (humidity, temperature, checksum) + sensor pin model (self-model) | 4 readings incl. negative temperature, back-to-back reads, start pulse 1.000 ms; planted bad checksum, missing sensor and stuck-high bit | Aosong AM2302 data sheet |
| 61 | NES / Famicom gamepad read (latch, clock, data) | `nes_gamepad_read.pasm` | 12 | 1 | sigrok `spi` (CPOL 1, CPHA 0) stacked with `nes_gamepad` (button names) + pad model (self-model) | 5 button sets incl. none and all, LATCH 12 us, CLK 6 us low / 6 us high asserted | NES controller protocol (community documentation) |
| 62 | Microwire master for 93C46 (read, write, erase, EWEN/EWDS, sequential read, ready poll with timeout) | `microwire_93xx.pasm` | 35 | 1 | sigrok `microwire` stacked with `eeprom93xx` (address 6, word 16) + 93C46 model (self-model) | write enable, write, read, erase, write disabled, busy forever (20 ms timeout), SK 200 / 143 kHz asserted | Microchip 93C46 / ST M93C46 data sheet |

Batch 2 notes: `can_rx` is listen-only (no ACK is driven) and re-synchronises only on SOF, so it tolerates about +-0.3 % bit-clock error over a 130-bit frame. The checks in `test_fw_can_rx.py` that flag the planted faults are the host-side destuffer and CRC-15, not sigrok (sigrok's decoder prints the CRC sequence but does not verify it).

