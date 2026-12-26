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

## Summary

127 programs. A program has the class of its worst gap, in the order of the table.

| Class | Programs, any host | Programs, host never late | Gaps, any host | Gaps, host never late |
|---|---:|---:|---:|---:|
| fixed | 11 | 44 | 957 | 1147 |
| bounded | 0 | 27 | 126 | 184 |
| anchored | 2 | 11 | 21 | 234 |
| data | 1 | 12 | 9 | 78 |
| host | 80 | 0 | 554 | 0 |
| line coder only | 8 | 8 | 0 | 0 |
| no pin events | 25 | 25 | 0 | 0 |

*No pin events* is not a gap in the analysis: these 25 programs never write a pin. 15 of them only receive or measure. The other 10 prepare words for a second program on the other engine, and the pins are analysed in the row of that program: `i2c_ctrl` (`ds1307_rtc`, `edid_read`, `eeprom24_rw`, `lm75_ctl`, `nunchuk_poll`, `pcf8563_rtc`, `tca6408a_gpio`, `uart_i2c_bridge`), `spdif_line` (`spdif_tx`), `aud_trace` (`aud_feed`). In such a pair the first program takes the place of the host in the classes above.

## All programs

Gaps are between consecutive events on any pin, in clocks. *Gaps* counts them per class: F fixed, B bounded, A anchored, D data, H host, U unknown. *Longest bounded* is the largest maximum among the gaps that have one. *After a wait* is the largest time from the end of a wait to the next pin event.

| Program | Clocks per tick | Class, any host | Class, host never late | Gaps | Shortest | Longest bounded | After a wait |
|---|---:|---|---|---|---:|---:|---:|
| `ac97_capture` | 4.88281 | no pin events | no pin events | none |  |  |  |
| `ac97_link` (line coder) | 4.88281 | host | bounded | 2F 1B 1H | 4 | 733 | 40 |
| `am230x_read` | 60 | host | bounded | 1F 1H | 6540 | 60120 | 120 |
| `apa102_tx` | 6 | host | fixed | 22F 4H | 6 | 36 | 36 |
| `arinc429_tx` | 60 | host | fixed | 8F 4H | 300 | 300 | 480 |
| `aud_feed` | 2 | no pin events | no pin events | none |  |  |  |
| `aud_trace` | 2 | fixed | fixed | 4F | 2 | 20 |  |
| `biss_c` | 60 | host | bounded | 11F 5H | 60 | 480 | 12360 |
| `can_ack_node` (line coder) | 3 | anchored | anchored | 2F 2A | 3 | 120 | 318 |
| `can_rx` | 6 | no pin events | no pin events | none |  |  |  |
| `can_tx` | 6 | host | anchored | 9H | 96 |  | 36 |
| `cec_initiator` | 3000 | host | bounded | 9F 2H | 36000 | 222000 | 63000 |
| `dali_tx` (line coder) | 25000 | line coder only | line coder only | none |  |  |  |
| `dcc_tx` | 120 | host | fixed | 16F 3H | 600 | 6000 | 5880 |
| `dcf77_tx` | 60000 | host | data | 2F 6H | 420000 | 12000000 | 300000 |
| `dmx512_rx` | 60 | no pin events | no pin events | none |  |  |  |
| `dmx512_tx` (line coder) | 240 | fixed | fixed | 1F | 240 | 240 |  |
| `ds1302_rtc` | 60 | host | bounded | 11F 7H | 60 | 300 | 300 |
| `ds1307_rtc` | 2 | no pin events | no pin events | none |  |  |  |
| `dshot600_tx` (line coder) | 12.5 | host | bounded | 3F 3H | 12 | 75 | 850 |
| `dsi_tx` | 2 | host | bounded | 2H | 20002 |  | 10000 |
| `edid_read` | 2 | no pin events | no pin events | none |  |  |  |
| `eeprom24_rw` | 2 | no pin events | no pin events | none |  |  |  |
| `em4100_rx` | 1920 | no pin events | no pin events | none |  |  |  |
| `em4305_rw` | 2 | host | bounded | 3F 5H | 1922 | 23040 | 1440 |
| `ethernet_rx` | 3 | no pin events | no pin events | none |  |  |  |
| `ethernet_tx` (line coder) | 3 | line coder only | line coder only | none |  |  |  |
| `flexray_tx` (line coder) | 6 | fixed | fixed | 1F | 6 | 6 |  |
| `freq_counter` | 2 | no pin events | no pin events | none |  |  |  |
| `hd44780_4bit` | 600 | host | bounded | 50F 5H | 600 | 2536800 | 3000 |
| `hd44780_busy` | 15 | host | fixed | 63F 3H | 15 | 1200105 | 30 |
| `hdlc_tx` (line coder) | 937.5 | fixed | fixed | 1F | 937 | 938 |  |
| `hx711_read` | 60 | host | anchored | 7F 1B 2H | 120 | 420 | 180 |
| `i2c_ctrl` | 30 | host | data | 19F 6B 48H | 30 | 90540 | 570 |
| `i2c_multimaster` | 30 | host | data | 20F 6B 69H | 30 | 90540 | 630 |
| `i2c_target` | 2 | anchored | anchored | 11A | 6 |  | 18 |
| `i2s_tx` | 18.6562 | host | fixed | 11F 2H | 18 | 19 | 19 |
| `iec_talker` | 600 | host | bounded | 28F 3B 6H | 1200 | 186600 | 4200 |
| `ir_nec_rx` | 1500 | no pin events | no pin events | none |  |  |  |
| `ir_nec_tx` | 197.367 | host | bounded | 7F 2B 2H | 789 | 271380 | 2172 |
| `ir_rc5_rx` | 6666.67 | no pin events | no pin events | none |  |  |  |
| `ir_rc5_tx` (line coder) | 53333.3 | line coder only | line coder only | none |  |  |  |
| `ir_rc6_tx` | 8889 | host | fixed | 12F 3H | 26667 | 160002 | 26667 |
| `ir_sirc_rx` | 1500 | no pin events | no pin events | none |  |  |  |
| `ir_sirc_tx` | 36000 | host | bounded | 14F 12B 2H | 36000 | 144000 | 72000 |
| `irda_sir_tx` | 32.5508 | host | data | 1F 2H | 97 | 98 | 4460 |
| `irigb_dc` | 15000 | host | fixed | 9F 6H | 30000 | 480000 | 45000 |
| `iso7816_t0_rx` | 372 | host | anchored | 1F 2H | 7440 | 7440 | 5952 |
| `j1708_tx` | 3125 | host | anchored | 9F 3H | 6250 | 6250 | 6250 |
| `joybus_host` | 10 | host | anchored | 5F 3H | 60 | 180 | 30 |
| `jtag_ctrl` | 4 | host | bounded | 4F 2H | 4 | 8 | 4 |
| `jtag_idcode_scan` | 4 | host | fixed | 18F 5H | 4 | 16 | 8 |
| `lin_master` (line coder) | 3125 | fixed | fixed | 1F | 3125 | 3125 |  |
| `lm75_ctl` | 2 | no pin events | no pin events | none |  |  |  |
| `lpc_host` | 2 | host | fixed | 46F 5H | 2 | 8 | 8 |
| `maple_tx` | 7 | host | fixed | 50F 5H | 7 | 42 | 21 |
| `max7219_display` | 6 | host | fixed | 31F 2H | 6 | 54 | 12 |
| `mcp3008_adc` | 15 | host | fixed | 7F 2H | 15 | 45 | 150 |
| `mdio_mgmt_write` | 12 | host | fixed | 11F 2H | 12 | 24 | 48 |
| `microwire_93xx` | 60 | host | bounded | 11F 1B 3H | 60 | 1200240 | 120 |
| `midi_tx` (line coder) | 1920 | fixed | fixed | 1F | 1920 | 1920 |  |
| `mil1553b_tx` (line coder) | 30 | host | data | 5F 6D 13H | 90 | 240 | 1200 |
| `miller_pcd_tx` | 35.3984 | host | data | 3F 12H | 141 | 142 | 390 |
| `modbus_rtu_master` (line coder) | 6250 | fixed | fixed | 1F | 6250 | 6250 |  |
| `morse_tx` | 2 | host | fixed | 2H | 1252 |  | 750 |
| `nes_gamepad_read` | 60 | host | fixed | 4F 2H | 120 | 720 | 60 |
| `nmea_tx` (line coder) | 12500 | line coder only | line coder only | none |  |  |  |
| `nrf24l01_xfer` | 3 | host | fixed | 13F 8H | 3 | 147 | 147 |
| `nunchuk_poll` | 60 | no pin events | no pin events | none |  |  |  |
| `onewire_ctrl` (line coder) | 60 | host | data | 4F 15H | 300 | 29340 | 480 |
| `onewire_search` | 60 | host | bounded | 19F 8H | 300 | 29340 | 24120 |
| `oregon_v3_tx` (line coder) | 29296.9 | line coder only | line coder only | none |  |  |  |
| `pcf8563_rtc` | 2 | no pin events | no pin events | none |  |  |  |
| `pdi_host` | 4 | host | bounded | 68F 24H | 4 | 24 | 28 |
| `pdm_tx` | 2 | fixed | fixed | 10F | 2 | 34 |  |
| `pocsag_tx` (line coder) | 50000 | fixed | fixed | 1F | 50000 | 50000 |  |
| `ps2_device_tx` | 300 | host | fixed | 32F 1H | 1200 | 2400 | 1200 |
| `ps2_host_rx` | 300 | no pin events | no pin events | none |  |  |  |
| `ps2_host_tx` | 300 | host | bounded | 3F 19B 11H | 300 | 1200600 | 900 |
| `ps2_rx` | 30 | no pin events | no pin events | none |  |  |  |
| `pt2262_tx` | 2625 | host | fixed | 22F 6H | 21000 | 63000 | 15750 |
| `pwm_capture` | 30 | no pin events | no pin events | none |  |  |  |
| `pwm_servo` | 60 | data | data | 1F 2D | 180 | 240 |  |
| `qi_tx` | 1000 | host | fixed | 2F 3H | 2000 | 15000 | 2000 |
| `quadrature_dec` | 30 | no pin events | no pin events | none |  |  |  |
| `quadrature_gen` | 600 | host | bounded | 6F 6H | 2400 | 2400 | 3000 |
| `rdm_controller` | 30 | host | anchored | 6F 5H | 120 | 11580 | 90 |
| `sd_native_cmd` | 15 | host | data | 6F 31B 10H | 6 | 150 | 120 |
| `sd_spi_init` | 15 | host | data | 7F 29B 8H | 3 | 345 | 75 |
| `sda2506_host` | 60 | host | fixed | 22F 3H | 60 | 612120 | 660 |
| `seg7_drive` | 30 | host | bounded | 2H | 60 |  | 30 |
| `sent_tx` (line coder) | 180 | host | bounded | 7F 3B 2H | 180 | 20520 | 20520 |
| `sk6812_rgbw_tx` | 9 | host | fixed | 4F 2H | 18 | 36 | 36 |
| `smbus_host` | 30 | host | anchored | 38F 12B 5A 85H | 30 | 1800540 | 630 |
| `smbus_pec_tx` (line coder) | 2 | line coder only | line coder only | none |  |  |  |
| `smpte_ltc` | 500 | host | fixed | 3H | 2500 |  | 2500 |
| `solight_te44_tx` (line coder) | 720 | host | bounded | 8F 2H | 1440 | 115920 | 133200 |
| `spdif_line` (line coder) | 9.76562 | line coder only | line coder only | none |  |  |  |
| `spdif_tx` | 2 | no pin events | no pin events | none |  |  |  |
| `spi_ctrl` | 2 | host | fixed | 7F 2H | 2 | 12 | 106 |
| `spi_sink` | 2 | host | fixed | 6F 2H | 2 | 4 | 6 |
| `spi_target` | 2 | host | anchored | 1A 1H | 10 |  | 2 |
| `spiflash_cmd` | 6 | host | fixed | 8F 2H | 6 | 24 | 24 |
| `ssi_encoder` | 60 | host | bounded | 2F 2H | 60 | 60 | 120 |
| `st7735_write` | 2 | host | fixed | 7F 3H | 2 | 8 | 12 |
| `stepper_stepdir` | 60 | host | bounded | 2F 6H | 240 | 240 | 420 |
| `swd_ctrl` | 8 | host | fixed | 33F 13H | 8 | 1064 | 72 |
| `swim_host` | 3.75 | host | anchored | 13F 20H | 15 | 30004 | 184 |
| `t55xx_write` | 160 | host | bounded | 2F 6H | 160 | 160 | 1120 |
| `tca6408a_gpio` | 2 | no pin events | no pin events | none |  |  |  |
| `tdm_audio_tx` | 4.86328 | host | fixed | 10F 1H | 4 | 10 | 0 |
| `tlc5620_dac` | 60 | host | fixed | 8F 3H | 60 | 120 | 300 |
| `tm1637_display` | 60 | host | fixed | 10F 5H | 120 | 300 | 180 |
| `uart_i2c_bridge` | 520.832 | no pin events | no pin events | none |  |  |  |
| `uart_rs485_tx` (line coder) | 520.832 | host | data | 1F 3H | 1562 | 1563 | 3646 |
| `uart_rx` | 15 | no pin events | no pin events | none |  |  |  |
| `uart_rx_line` | 520.832 | no pin events | no pin events | none |  |  |  |
| `uart_tx` | 30 | host | fixed | 3F 3H | 60 | 60 | 30 |
| `uart_tx_line` (line coder) | 520.832 | fixed | fixed | 1F | 520 | 521 |  |
| `usb_ls_ep0` (line coder) | 40 | host | data | 2A 1D 1H | 242 |  | 42 |
| `usbpd_bmc_tx` (line coder) | 100 | fixed | fixed | 1F | 100 | 100 |  |
| `wh2_tx` (line coder) | 1200 | host | bounded | 4F 2H | 2400 | 91200 | 174000 |
| `wiegand_rx` (line coder) | 120 | line coder only | line coder only | none |  |  |  |
| `wiegand_tx` (line coder) | 3000 | host | bounded | 3F 4H | 3000 | 6000 | 399000 |
| `ws2801_tx` | 6 | host | bounded | 3F 2H | 6 | 6 | 18 |
| `ws2811_tx` | 6 | host | fixed | 4F 2H | 30 | 78 | 72 |
| `ws2812_tx` | 7.5 | host | fixed | 4F 2H | 22 | 45 | 30 |

## Not handled

Nothing: the tool follows every instruction of every program.
