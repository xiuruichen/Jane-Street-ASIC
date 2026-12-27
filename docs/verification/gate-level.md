# Firmware on the gates

The firmware tests run on a Python model of the chip. This page describes how the same tests are repeated on the
gate-level netlist of the finished layout, what that proves, and what it does not.

## Method

1. **The tests touch only pins.** Programs, configuration and data enter over the SPI host pins. Python peers (an EEPROM,
   a USB host, a CAN node) answer on the protocol pins.
2. **Record.** A pytest plugin, [`gl_shadow.py`](../../test/gl/gl_shadow.py), stores all 24 pins of the model on every clock:
   16 bits in, 24 bits out (8 of them output enables).
3. **Judge.** The test itself decides if the waveform is right, with sigrok, scapy, a CRC library or a reference decoder.
4. **Replay.** Only if the test passes, the recorded inputs go into the netlist, compiled with Verilator by
   [`replay.cpp`](../../test/gl/replay.cpp). Every flip-flop and SRAM word starts from a random value. The netlist must
   drive the same outputs on every clock.

The step from 3 to 4 carries the decoder's verdict to the gates: the netlist produced exactly the waveform that the decoder
accepted.

**The netlist** is the one in the submission artifact of the layout run. The report prints its SHA-256 hash and the commit it
was built from. Combinational cells are copied unchanged from the PDK's Verilog. The one flip-flop type has timing
checks that Verilator does not support, so [`cells.py`](../../test/gl/cells.py) replaces it with an equivalent `always` block,
and stops with an error if it meets any other sequential cell. The SRAM macros use a behavioural model.

## Can it fail?

A comparison that cannot fail is worth nothing. Two controls run every time:

- [`control.py`](../../test/gl/control.py) accepts a correct UART trace, then flips one recorded output bit in three places. Each
  must be reported at exactly that clock.
- One firmware test puts an old clock-recovery rule back into the model, to show that the rule loses a frame. The netlist
  has the new rule, so there the two must differ. If they agree, the run fails.

Runs that cannot be replayed are counted and listed, never dropped. They are tests that change the model behind its pins, or
that use a number of engines other than two.

## What it found

`stepper_stepdir.pasm` and `quadrature_gen.pasm` ended with a jump to a label after their last instruction. The author expected
the hardware loop (`.wrap`) to return to the start. The loop acts when an instruction *completes*, so the jump left the program and ran
an unwritten word. The model had zeros there, and the word zero means "jump to 0", so the tests passed. The netlist had
random words, and a direction pin was wrong.

- Both programs now jump to the loop start.
- The assembler rejects a jump, a timeout target or a jump table whose target lies past the last instruction.
- The model's test bench now fills instruction and data memory with random words, so the model tests can find this too.

The first complete run also showed a weakness in a test. The UART test had set the model to 4-word FIFOs, while the chip has
2-word FIFOs, so the model accepted a byte that the chip drops. The test now uses the chip's depth.

## Limits

- **No gate delays.** This replay runs without back-annotated timing. Three programs also run with the extracted delays in all
  three corners ([`test/sdf`](../../test/sdf/README.md)). Setup and hold of every path come from static timing analysis.
- **Observed waveforms only.** Agreement is shown for these runs. Statements about *all* programs are in [`formal.md`](formal.md).
- **Pins only.** Internal state is not compared here. The lockstep tests do that on the RTL.

## Run it

The workflow [`gl-firmware`](../../.github/workflows/gl-firmware.yaml) takes the run number of any layout run and tests its
netlist. Locally, with the PDK and Verilator installed:

```sh
. scripts/env.sh
make -f test/gl/Makefile NETLIST=path/to/tt_um_lyrebird.v OUT=/tmp/gl control
cd sw && PYTHONPATH=../test/gl:$PWD python -m pytest -p gl_shadow --div-min=2 --gl-sim /tmp/gl/glsim tests/test_fw_uart.py
```

## Result

Layout: tag `v6-closes`. Replay: [run 51749356591](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51749356591).

The netlist comes from layout run 51655282802 (`f8f9cbb`). The tests and the model are from `143c4e1`, which has the same RTL. All 31 [recordings of real devices](real-captures.md) are among the replayed tests.

- Netlist: sha256 `a74e8d4616443ff830475f4fa19f88fa6e8b9849b1279dffc7cae9f998abd719`, built from commit `f8f9cbbf9b0c4502e026b660c8c5ae2a8971e818`.
- 1476 chip runs from 1338 tests match the golden model on every output pin at every clock: 672,805,359 clocks (11.21 s of chip time at 60 MHz).
- 127 of 127 firmware files ran.
- 0 runs differ. 3 runs could not be replayed (the test changes the model behind its pins, or uses another engine count).
- 1 control run with a fault planted in the model: the netlist differs, as it must.
- Every clock is accounted for: the tests ran 672,890,097 clocks on model chips. 672,805,359 match, 48,194 are in the runs that could not be replayed, 36,544 are in the control run and 0 are missing.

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
| programs a test builds from changed source: planted faults and their controls | 4 | 8 | 334,912 |

A run with a different program on each engine counts in two rows, so the rows add up to more than the totals above.

The replay recognises a program by the comment at the top of its file. A version that a test broke on purpose therefore counts in the row of its program, unless the test also changed that comment. A planted fault must show the same wrong waveform on the netlist as on the model.

### Not replayable

- `tests/test_spi_e2e.py::test_uart_tx_load_configure_start_run_over_spi[4-3]`: backdoor: 3 engines
- `tests/test_spi_e2e.py::test_two_engine_uart_bridge_over_spi_with_tx_ring[3]`: backdoor: 3 engines
- `tests/test_spi_e2e.py::test_uart_tx_load_configure_start_run_over_spi[8-3]`: backdoor: 3 engines

These three tests build a chip with three engines. The layout has two.

### Controls

- `tests/test_fw_ethernet_rx.py::test_old_resync_rule_would_lose_the_fast_frame`: control: differs as it must, clk 29180: uo_out 80 want 00, uio_out 00 want 00, uio_oe 00 want 00
