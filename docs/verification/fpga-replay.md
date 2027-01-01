# The final netlist on a real FPGA

On January 1, 2027, the gate-level netlist of the submitted layout ran on an Artix-7 200T. It repeated every accepted
chip run of the firmware test suite, and then it read a real flash memory chip.

## The firmware tests again

- **1,476 chip runs, 672,805,359 clocks, 127 program files: no difference.** All 24 output signals (`uo_out`, `uio_out`,
  `uio_oe`) are compared with the golden model on every clock, through a CRC-64.
- Many of these runs are equal on the pins. They come down to 1,345 different traces with 595,360,712 clocks. 1,316 of
  the traces ran without a pause of the clock. In the other 29 the serial link was too slow, and the clock of the chip
  and the player waited together.
- Nine traces with a planted fault were played too. All nine differ, as they must. Three further runs use a model with
  three engines, which the chip does not have, so neither the gates nor the board can play them.
- The board's log lists 1,471 plays with 679,655,624 clocks: the traces, 117 repeats of them and the nine planted faults.

| | |
|---|---|
| Board | SQRL Acorn CLE-215+ (XC7A200T), a shared remote board of [fpgas.online](https://fpgas.online) |
| Clock | 40 MHz |
| Netlist | layout `v6-closes`, SHA-256 `a74e8d46...`, checked by the workflow before the build |
| Bitstream | workflow `fpga-replay`, 40 MHz job of run 53104234688, SHA-256 `2522195d...` |
| Recorded runs | workflow `gl-firmware`, run 53104085755 |
| Time on the board | 341 s, loading over a 2.5 Mbaud serial port |

That workflow run is marked as failed because it also tried a 60 MHz build. It reached 46 MHz and was dropped. Later runs
of the workflow give a bitstream with another hash, which has not been on the board. The one that ran is in the release.

## A real device: SPI flash memory

The board has an Infineon S25FL256S flash memory. A second bitstream connects the chip's pins P0, P1, P2 and P8 to it and
a serial bridge to the chip's SPI host port. Nothing is recorded here: the flash answers, and the chip samples the answer.

The firmware is [`nrf24l01_xfer.pasm`](../../sw/firmware/nrf24l01_xfer.pasm), written earlier for a radio chip and not
changed. It clocks the flash at 3.3 MHz.

| Check | Result |
|---|---|
| Self-test through the host port: data memory, both program memories, both engines | pass |
| Identification (command `9F`) | `0102194d0180`, as the board's own tool reads it |
| First image in the flash, 2,051,024 bytes from address 0 (command `03`) | no byte differs from the image file |
| Second image, 2,281,320 bytes from address 0x400000 | no byte differs from the image file |
| Control: 4,096 bytes read from address 1, compared with the file from byte 0 | differs, as it must |

The bitstream comes from workflow `fpga-replay`, run 53108754255, SHA-256 `82506baa...`. It is in
the release `v6-closes` with the output of the board (`fpga-flash.tar.xz`). The flash was only read.

The board found one mistake, in our host script. The self-test passed after loading the bitstream and failed when an
earlier program had used the chip, because the script did not restart the engines. That is what
[the manual](../host.md#reloading-one-engine-while-the-other-runs) says will happen, and the golden model fails in the
same way. The script is fixed, and its test now runs on a used chip too.

## What this does not show

- It is the logic of the netlist, not its timing. The gates became lookup tables, and 40 MHz is the speed of this FPGA
  build, not of the chip. The chip's 60 MHz rests on the sign-off ([pin timing](pin-timing.md)).
- The three SRAM macros are block RAM.
- The first test plays recorded inputs. The flash memory is the only live device the chip has talked to.

## Repeat it

`fpga-replay.tar.xz` in the release [`v6-closes`](https://github.com/xiuruichen/Jane-Street-ASIC/releases/tag/v6-closes)
holds the bitstream, the recorded runs and the board's answers. Its SHA-256 is
`745e950a1a4996e2bdcba32e2ae9462efac275b145a7817cf10754b36004219c`. The workflow `fpga-replay` joins these answers with
the test reports again and fails if one chip run is missing. How it works, and how to play the runs on a board:
[`fpga/replay`](../../fpga/replay/README.md).

## By program file

| Firmware | Tests | Chip runs | Clocks |
|---|---:|---:|---:|
| `ac97_capture.pasm` | 1 | 1 | 65,540 |
| `ac97_link.pasm` | 1 | 1 | 65,540 |
| `am230x_read.pasm` | 10 | 10 | 3,081,642 |
| `apa102_tx.pasm` | 2 | 2 | 55,752 |
| `arinc429_tx.pasm` | 10 | 10 | 1,298,328 |
| `aud_feed.pasm` | 1 | 1 | 36,644 |
| `aud_trace.pasm` | 1 | 1 | 36,644 |
| `biss_c.pasm` | 12 | 14 | 1,942,136 |
| `can_ack_node.pasm` | 43 | 44 | 4,644,065 |
| `can_rx.pasm` | 21 | 21 | 2,044,967 |
| `can_tx.pasm` | 7 | 7 | 429,086 |
| `cec_initiator.pasm` | 12 | 12 | 4,672,012 |
| `dali_tx.pasm` | 2 | 2 | 3,799,528 |
| `dcc_tx.pasm` | 18 | 18 | 24,433,944 |
| `dcf77_tx.pasm` | 7 | 7 | 8,916,812 |
| `dmx512_rx.pasm` | 18 | 18 | 1,884,964 |
| `dmx512_tx.pasm` | 11 | 11 | 4,697,000 |
| `ds1302_rtc.pasm` | 13 | 13 | 3,203,528 |
| `ds1307_rtc.pasm` | 12 | 12 | 3,103,760 |
| `dshot600_tx.pasm` | 1 | 1 | 97,732 |
| `dsi_tx.pasm` | 1 | 1 | 4,971,970 |
| `edid_read.pasm` | 14 | 14 | 15,307,656 |
| `eeprom24_rw.pasm` | 2 | 2 | 403,232 |
| `em4100_rx.pasm` | 60 | 61 | 20,405,745 |
| `em4305_rw.pasm` | 1 | 1 | 4,522,586 |
| `ethernet_rx.pasm` | 64 | 75 | 4,320,522 |
| `ethernet_tx.pasm` | 15 | 15 | 9,026,982 |
| `flexray_tx.pasm` | 15 | 15 | 4,453,558 |
| `freq_counter.pasm` | 4 | 5 | 864,856 |
| `hd44780_4bit.pasm` | 3 | 3 | 4,651,440 |
| `hd44780_busy.pasm` | 9 | 9 | 15,723,846 |
| `hdlc_tx.pasm` | 2 | 2 | 1,482,884 |
| `hx711_read.pasm` | 4 | 4 | 317,992 |
| `i2c_ctrl.pasm` | 110 | 113 | 47,903,904 |
| `i2c_multimaster.pasm` | 28 | 36 | 7,577,272 |
| `i2c_target.pasm` | 4 | 4 | 512,778 |
| `i2s_tx.pasm` | 9 | 11 | 5,064,168 |
| `iec_talker.pasm` | 13 | 14 | 7,597,826 |
| `ir_nec_rx.pasm` | 12 | 12 | 32,049,007 |
| `ir_nec_tx.pasm` | 3 | 3 | 7,154,756 |
| `ir_rc5_rx.pasm` | 17 | 17 | 5,904,758 |
| `ir_rc5_tx.pasm` | 3 | 3 | 2,226,720 |
| `ir_rc6_tx.pasm` | 15 | 15 | 1,975,786 |
| `ir_sirc_rx.pasm` | 18 | 18 | 5,124,110 |
| `ir_sirc_tx.pasm` | 7 | 7 | 6,137,516 |
| `irda_sir_tx.pasm` | 3 | 3 | 786,230 |
| `irigb_dc.pasm` | 12 | 12 | 925,918 |
| `iso7816_t0_rx.pasm` | 18 | 18 | 19,198,140 |
| `j1708_tx.pasm` | 6 | 6 | 3,363,892 |
| `joybus_host.pasm` | 17 | 17 | 1,359,572 |
| `jtag_ctrl.pasm` | 2 | 2 | 43,804 |
| `jtag_idcode_scan.pasm` | 13 | 13 | 495,036 |
| `lin_master.pasm` | 6 | 7 | 14,673,974 |
| `lm75_ctl.pasm` | 20 | 22 | 6,319,492 |
| `lpc_host.pasm` | 18 | 18 | 1,436,396 |
| `maple_tx.pasm` | 12 | 12 | 1,400,252 |
| `max7219_display.pasm` | 2 | 2 | 61,512 |
| `mcp3008_adc.pasm` | 4 | 4 | 149,648 |
| `mdio_mgmt_write.pasm` | 2 | 2 | 51,784 |
| `microwire_93xx.pasm` | 6 | 6 | 1,635,732 |
| `midi_tx.pasm` | 2 | 2 | 2,791,384 |
| `mil1553b_tx.pasm` | 15 | 15 | 846,988 |
| `miller_pcd_tx.pasm` | 21 | 21 | 8,920,307 |
| `modbus_rtu_master.pasm` | 6 | 6 | 14,041,470 |
| `morse_tx.pasm` | 1 | 1 | 934,918 |
| `nes_gamepad_read.pasm` | 15 | 15 | 383,328 |
| `nmea_tx.pasm` | 4 | 4 | 9,326,157 |
| `nrf24l01_xfer.pasm` | 3 | 3 | 219,060 |
| `nunchuk_poll.pasm` | 11 | 11 | 8,858,698 |
| `onewire_ctrl.pasm` | 12 | 12 | 3,541,824 |
| `onewire_search.pasm` | 15 | 15 | 20,656,296 |
| `oregon_v3_tx.pasm` | 16 | 16 | 100,698,738 |
| `pcf8563_rtc.pasm` | 12 | 12 | 3,737,744 |
| `pdi_host.pasm` | 19 | 19 | 1,863,094 |
| `pdm_tx.pasm` | 7 | 7 | 494,968 |
| `pocsag_tx.pasm` | 11 | 11 | 1,819,154 |
| `programs a test builds from changed source` | 4 | 8 | 334,912 |
| `ps2_device_tx.pasm` | 2 | 2 | 1,106,744 |
| `ps2_host_rx.pasm` | 6 | 6 | 1,229,081 |
| `ps2_host_tx.pasm` | 4 | 4 | 2,014,160 |
| `ps2_rx.pasm` | 3 | 3 | 912,622 |
| `pt2262_tx.pasm` | 11 | 11 | 423,188 |
| `pwm_capture.pasm` | 6 | 6 | 717,764 |
| `pwm_servo.pasm` | 3 | 3 | 4,616,420 |
| `qi_tx.pasm` | 12 | 12 | 478,984 |
| `quadrature_dec.pasm` | 14 | 15 | 1,576,290 |
| `quadrature_gen.pasm` | 3 | 3 | 243,268 |
| `rdm_controller.pasm` | 46 | 46 | 18,844,158 |
| `sd_native_cmd.pasm` | 11 | 11 | 3,313,568 |
| `sd_spi_init.pasm` | 4 | 5 | 1,498,828 |
| `sda2506_host.pasm` | 1 | 1 | 1,949,388 |
| `seg7_drive.pasm` | 1 | 1 | 39,340 |
| `sent_tx.pasm` | 2 | 2 | 163,256 |
| `sk6812_rgbw_tx.pasm` | 1 | 1 | 57,692 |
| `smbus_host.pasm` | 17 | 22 | 15,598,836 |
| `smbus_pec_tx.pasm` | 5 | 5 | 629,366 |
| `smpte_ltc.pasm` | 13 | 13 | 2,948,589 |
| `solight_te44_tx.pasm` | 19 | 19 | 12,223,972 |
| `spdif_line.pasm` | 13 | 13 | 1,158,272 |
| `spdif_tx.pasm` | 13 | 13 | 1,158,272 |
| `spi_ctrl.pasm` | 47 | 47 | 1,222,328 |
| `spi_sink.pasm` | 1 | 1 | 28,520 |
| `spi_target.pasm` | 40 | 44 | 1,063,956 |
| `spiflash_cmd.pasm` | 2 | 2 | 54,968 |
| `ssi_encoder.pasm` | 9 | 9 | 827,252 |
| `st7735_write.pasm` | 1 | 1 | 7,226,940 |
| `stepper_stepdir.pasm` | 3 | 3 | 1,257,572 |
| `swd_ctrl.pasm` | 2 | 2 | 97,160 |
| `swim_host.pasm` | 17 | 18 | 3,870,054 |
| `t55xx_write.pasm` | 13 | 13 | 19,666,602 |
| `tca6408a_gpio.pasm` | 12 | 12 | 7,555,924 |
| `tdm_audio_tx.pasm` | 9 | 9 | 244,926 |
| `tlc5620_dac.pasm` | 2 | 2 | 68,568 |
| `tm1637_display.pasm` | 2 | 2 | 177,772 |
| `uart_i2c_bridge.pasm` | 2 | 2 | 252,504 |
| `uart_rs485_tx.pasm` | 3 | 3 | 287,590 |
| `uart_rx.pasm` | 2 | 2 | 49,208 |
| `uart_rx_line.pasm` | 48 | 127 | 39,354,004 |
| `uart_tx.pasm` | 3 | 3 | 48,194 |
| `uart_tx_line.pasm` | 21 | 23 | 19,994,358 |
| `usb_ls_ep0.pasm` | 30 | 40 | 22,134,422 |
| `usbpd_bmc_tx.pasm` | 22 | 22 | 7,173,900 |
| `wh2_tx.pasm` | 17 | 17 | 3,931,964 |
| `wiegand_rx.pasm` | 4 | 4 | 15,496,840 |
| `wiegand_tx.pasm` | 3 | 3 | 2,262,596 |
| `ws2801_tx.pasm` | 11 | 11 | 844,254 |
| `ws2811_tx.pasm` | 2 | 2 | 167,486 |
| `ws2812_tx.pasm` | 10 | 10 | 4,300,136 |
