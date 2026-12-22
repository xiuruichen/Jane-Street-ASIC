# Low-speed USB device: full enumeration on the bit-engines (U1)

A USB 1.1 low-speed device (1.5 Mb/s, D- = P0, D+ = P1, external D- pull-up) enumerates
against an independent host model on the cycle-exact `Chip` model at f_clk = 60 MHz
(40 clks per bit). Tests: `sw/tests/test_usb_enum.py` (with `usb_bench.py`), host and
trace decoder: `sw/lyrebird/usb_host.py`.

## What runs where

| Part | Where |
|---|---|
| SYNC, NRZI, bit stuffing, EOP, CRC5/CRC16 check and generation, handshakes, address filter, reset detection | bit-engines, firmware `sw/firmware/usb_ls_ep0.pasm` (256 instructions) |
| EP0 control: descriptors, requests, DATA0/DATA1 toggle, retransmission, SET_ADDRESS, HID reports | SPI host (the external MCU), `DeviceCtl` in `usb_bench.py`, using only the documented host interface (`docs/protocols.md`) |

Engine split (2 engines, the N=2 baseline): engine 0 is endpoint 0 (`USB_ADDR` 0, IRQ 0 reset,
1 ack, 4 sent); engine 1 runs the same program as endpoint 1 for the HID interrupt IN
(`USB_ADDR` 0x80, IRQ 3 reset, 2 ack, 5 sent; the address is `addr | ep << 7`). Both engines
see the whole bus and ignore tokens that do not match their MATCH value. Each is 256
instructions (of 256). DMEM: four rings, 96 of 512 words (TX 32 + RX 16 per engine).
Changes to the firmware for U1: `SENT_IRQ` (raised after each DATA packet is sent, so the SPI host
can tell "sent, not acknowledged" from "not yet sent" and retransmit with the same toggle),
`FAST_DIV` (system-clock-rate divider, default 1) and removal of one `nop [1]` in `start_reply`
(turnaround margin, see below).

## Oracles (independent of the chip model)

Searched first (none of these gives a ready low-speed host at signal level in Python):

| Candidate | Result |
|---|---|
| cocotbext-usb | not on PyPI; GitHub project targets cocotb RTL simulation (high-speed oriented); not used |
| usb-protocol (Great Scott Gadgets) 0.9.1 | used: emits the device, configuration, HID and string descriptors on the device side (`DeviceDescriptorCollection`) and parses them on the host side (`DeviceDescriptor`, `ConfigurationDescriptor`, `InterfaceDescriptor`, `EndpointDescriptor`, `StringDescriptor`). It has no packet or CRC layer |
| crccheck 1.3.1 | used: CRC-16/USB for every host packet and every device packet check (CRC5 is not byte aligned, so it is in `usb_host.py`, pinned to spec vectors) |
| sigrok `usb_signalling`, `usb_packet`, `usb_request` | used as passive oracles on one VCD of the whole bus (both directions): packet decode, CRC5/CRC16 ok/err, request decode with ACK status |
| pyusb | needs a real device; not used |

The host state machine, the NRZI/stuffing encoder and an edge-based trace decoder are written in
`usb_host.py` (minimal). Every packet on the trace, both directions, is checked by the in-repo decoder
(structure, CRC-16 by crccheck, EOP) and by the three sigrok decoders. The decoder reads only the D-/D+ trace.

## Enumeration sequence (all steps pass)

bus reset, GET_DESCRIPTOR device (8, then 18), SET_ADDRESS 5, GET_DESCRIPTOR configuration (9, then 34 bytes),
string descriptors (language IDs, manufacturer, product, serial), SET_CONFIGURATION 1, HID SET_IDLE, HID report
descriptor (63 bytes), vendor IN request ("Lyrebird"), vendor OUT request (LED bits), GET_CONFIGURATION, an
unsupported request (STALL), then HID keyboard interrupt IN on EP1: NAK while idle, key down / key up reports
with DATA0/DATA1 toggling. The host also sends the low-speed keep-alive (EOP only) every 1 ms of bus time.

Time scale, stated honestly: the default run uses a 100 us bus reset (6000 clks), 100 us reset recovery,
100 us SET_ADDRESS recovery and a 200 us HID poll interval, so the Python model finishes in about a minute.
The slow test `test_full_scale_reset_10ms` uses the real values: SE0 for 10 ms (600000 clks, USB 2.0 7.1.7.5),
10 ms recovery and 2 ms SET_ADDRESS recovery. The firmware detects reset after SE0 for 600 divider ticks
(10 us at divider 1, 20 us at divider 2), above the 2.5 us minimum of 7.1.7.5 and well below 10 ms.
The HID endpoint declares bInterval 10 ms but is polled faster in simulation.

## Timing assertions on the trace (60 MHz)

Measured from the bus trace (D-/D+), not from model internals:

- Device bit period is a whole multiple of 40 clks on every edge (1.5 Mb/s).
- SYNC starts with K (D+ high, D- low), idle is J (D- high): low-speed polarity.
- EOP: SE0 for 75 to 90 clks (two bit times, 1.25 to 1.5 us), then J, for every packet of both directions.
- Device turnaround, host EOP J edge to device SYNC edge: at most 7.5 bit times = 300 clks (USB 2.0 7.1.18.1) and at least 2 bit times.
  Nominal enumeration (divider 1): min 104, max 150 clks, margin 150 clks (3.75 bit times) over 98 device packets.
  Worst case is an ACK to a DATA packet (CRC check over 16 bits before replying); IN replies take 119 clks.
  With every system-clock-rate section at divider 2 (`FAST_DIV` 2): the pipelined-fetch minimum. The first firmware gave a worst case of 262 clks
  (margin 38 clks, 0.95 bit times). The CRC tail is now 8 bits per pass, the EOP hunt polls in two of every three slots, the
  CRC unit stays enabled across the ACK, and the two SETUP words are pushed while the ACK is on the wire. Measured worst case 198 clks
  (margin 102 clks, 2.55 bit times) over SETUP data with heavy stuffing (`test_usb_ls_turnaround_margin_with_stuffed_data`) and the
  status stage; typical 158 clks. A whole enumeration at divider 2: min 146, max 198 clks over 92 packets (`test_enumeration_divider_at_least_2`). Every response in `test_fw_usb_ls.py` is held to 200 clks at both dividers.
  `verify_wire` fails with the margin printed if a model change (for example a bit-serial CRC that stalls
  `CRC EMIT`) pushes this past 7.5 bit times.
- Host clock +-1.5 percent (USB 2.0 7.1.11, low-speed data rate tolerance): the whole enumeration passes with the
  host at 0.985 and 1.015 of the nominal bit period; the engines' edge-resync divider tracks the host edges.

## Robustness (seeded, random)

`test_enumeration_with_random_faults`: SETUP data with a bad CRC-16 (20 percent) and tokens with a bad CRC-5 (10 percent)
are ignored by the device (no handshake, no state change); the host times out and retries; the host drops
its ACK of device data (20 percent, device resends the same DATA toggle); the host ACK is damaged on the wire
(20 percent, the device resends the old toggle and the host discards the duplicate); the SPI host defers
queuing a reply (35 percent), so the device NAKs and the host retries. `test_crc_error_packets_are_ignored` checks the
silence deterministically.

## Trace excerpt (sigrok, from the generated log)

```
usb_packet-1: SETUP ADDR 0 EP 0
usb_packet-1: DATA0 [ 80 06 00 01 00 00 08 00 ]
usb_packet-1: ACK
usb_packet-1: IN ADDR 0 EP 0
usb_packet-1: DATA1 [ 12 01 10 01 00 00 00 08 ]
usb_packet-1: ACK
usb_packet-1: OUT ADDR 0 EP 0
usb_packet-1: DATA1 [ ]
usb_request-1: SETUP in: [ 80 06 00 01 00 00 08 00 ][ 12 01 10 01 00 00 00 08 ] : ACK
usb_request-1: SETUP out: [ 00 05 05 00 00 00 00 00 ][ ] : ACK
usb_request-1: SETUP in: [ 80 06 00 01 00 00 12 00 ][ 12 01 10 01 00 00 00 08 09 12 59 4C 00 01 01 02 03 01 ] : ACK
```

## Artifacts

The tests write `usb-enum.vcd` (real time, 1 ns timescale) and `usb-enum-sigrok.txt` (full sigrok decode)
to `$USB_ARTIFACT_DIR` (default `/tmp/usb-artifacts`). They are not committed.

## Limits

- The control-transfer policy is on the SPI host; the engines do not parse requests. A device with no external MCU
  would need request handling in firmware (not done).
- OUT data stages are not supported (only the zero-length status OUT); SOF and isochronous are not applicable at low speed.
- The data-toggle recovery relies on `SENT_IRQ` plus the absence of `ACK_IRQ` at the next SPI service.
