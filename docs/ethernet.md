# 10BASE-T transmit (E1)

Lyrebird sends a UDP/IPv4 Ethernet frame at 10 Mbit/s with the line coding, CRC32 FCS and idle pulses done by engine hardware, not by program instructions. This page says what was measured on the chip model and what it was checked against. Everything here is the Python `Chip` model at 60 MHz, loaded and started over the SPI host path. It is not RTL, gate-level or silicon.

- Firmware: [`sw/firmware/ethernet_tx.pasm`](../sw/firmware/ethernet_tx.pasm), 57 instructions, one engine. P13 and P14 are the positive and negative inputs of an external line driver (10 = +V, 01 = -V, 00 = zero). It was written by Max Sun; E1 did not change it.
- Test: [`sw/tests/test_eth_e1.py`](../sw/tests/test_eth_e1.py) (older tests of the same firmware: `test_fw_ethernet.py`).
- Sample capture: [`docs/ethernet/lyrebird-udp.pcap`](ethernet/lyrebird-udp.pcap), the frame recovered from the simulated line trace.
- Playground: the `ethernet_tx` example on the website runs this frame and draws P13/P14.

## How a frame is made

The host pushes the MAC frame (destination MAC to payload, 14 to 1514 bytes, padded to 60 by the host) into the TX ring with `ethernet_tx_words`. The firmware adds the preamble (seven `0x55`) and SFD (`0xD5`), sends the bytes through `OUT LINE` (Manchester coder, differential output), and `CRC EMIT` appends the FCS from CRC bank A (`CRC32_ETH`, the CRC unit taps the same bit stream the coder sends). It then queues the positive end pulse (TP_IDL), waits for the coder to drain, returns the line to zero volts, and waits at least 96 bit times. With no frame queued it sends a normal link pulse every 16 ms.

Clock: `div=3`, one tick is 3 clks, one coder slot per tick. A bit cell is two slots = 6 clks = 100 ns exactly, a half bit is 3 clks = 50 ns.

## Test frame

Ethernet II, dst `02:00:00:00:00:02`, src `02:00:00:00:00:01`, IPv4 `192.0.2.1` to `192.0.2.2` (DF, TTL 64), UDP 1024 to 2048, payload `Hello from Lyrebird` (19 bytes). 61 bytes before the FCS (no padding needed), 73 bytes on the wire with preamble, SFD and FCS, 584 bit cells. The frame is built by scapy, which fills the IP and UDP checksums; nothing in `sw/` builds it.

## Independent oracles

| What | Checked by | Result |
|---|---|---|
| Line trace to bits | Edge-based Manchester decoder in the test: it finds the cell grid from the first edge, requires a transition in the middle of every cell and no edge anywhere else than cell start or middle, and reads the direction (-V to +V = 1). It does not sample at fixed offsets. | pass |
| Preamble, SFD | decoded bytes are `55 55 55 55 55 55 55 d5` | pass |
| Frame bytes | equal to the bytes scapy built | pass |
| FCS (computed by the on-chip CRC32 bank) | equals `zlib.crc32` over the frame, little-endian | pass |
| Padding and tail lengths | frames with payloads of 0, 1, 2, 3, 4 and 19 bytes back to back (padding to 60 bytes, all last-word lengths) decode and verify | pass |
| IPv4 header checksum, UDP checksum | recomputed by hand in the test (one's-complement sum, UDP pseudo header) and by scapy re-dissection | pass |
| pcap | the recovered MAC frame is written with `scapy.wrpcap` (DLT_EN10MB, no preamble or FCS) and parsed back with `scapy.rdpcap`: addresses, ports and payload `Hello from Lyrebird` | pass |
| tshark 4.2.2 | the same pcap through `tshark -o ip.check_checksum:TRUE -o udp.check_checksum:TRUE -T fields -e ip.checksum.status -e udp.checksum.status -e data.data`: both checksum statuses are 1 (verified good) and the data bytes are the payload | pass (tshark is not on the CI image; the test skips there. Run locally with `TSHARK=/path/to/tshark`) |
| Second line decoder | A sampling decoder with no edge search (levels at 1/4 and 3/4 of each cell). sigrok has no Manchester or Ethernet decoder (`sigrok-cli -L` lists only mdio), so this is the second method; it has the same author as the first, so it is a cross-check, not an independent oracle. | pass |

## Timing measured on the trace

Clause 14 of IEEE 802.3 (10BASE-T twisted-pair MAU) is the reference. Citations come from the UNH-IOL 10BASE-T MAU test suite (v5.2), which quotes IEEE 802.3-2008 clause 14, not from the standard itself (not freely available), so treat them as secondary: TP_IDL start waveform and link test pulse waveform are voltage-time templates in 14.3.1.2.1 (Figures 14-10 and 14-12); link silence 16 ms +-8 ms is 14.2.1.1; output timing jitter is 14.3.1.2.3 (zero crossings at 8.0 and 8.5 BT within +-11 ns with the twisted-pair model, +-20 ns without). The standard does not give TP_IDL as a single duration; the 250 ns minimum and 2.5-4.5 BT range used here come from a patent description and are unverified against the standard text.

| Item | Limit | Measured |
|---|---|---|
| Bit cell | 100 ns (10 Mbit/s) | 6 clks = 100.0 ns; 584 cells took exactly 584 x 6 clks |
| Half bit (mid-bit transition) | 50 ns | 3 clks = 50.0 ns; every edge sits at clk offset 0 or 3 of a 6-clk cell; pulse widths are only 3 or 6 clks |
| Data to FCS | no gap inside a frame | 0 clks: the FCS cells follow the last data cell on the same 6-clk grid (the decoder reads all 584 cells in one run and rejects any off-grid edge or missing mid-bit transition). Measured on the pre-M1 model; a bit-serial CRC change that delays `CRC EMIT` would show up here as a failure. |
| Frame start | preamble then SFD | `55` x7, `d5` |
| TP_IDL (end-of-frame positive level) | at least 250 ns (unverified, see above); the test asserts 300-450 ns | positive level for 21 clks = **350.0 ns** after the last bit cell, then 0 V. This is 100 ns above the 250 ns minimum. It was 250.0 ns (no margin) until the fix round, which changed `nop [2]` to `nop [4]` in the firmware body. Clock tolerance (100 ppm) is 0.035 ns at this length, so the margin covers slew and driver delay. |
| Interframe gap | at least 96 bit times (9.6 us) | 96 bit times or more between end of frame and next frame start, asserted for 6 back-to-back frames |
| Normal link pulse period | 16 ms +-8 ms | 16.001 ms (3.2 ms x 5, the loop runs 5 intervals of 64,000 ticks) |
| Normal link pulse width | 100 ns | 6 clks = 100.0 ns, positive polarity only |

## Jitter

60 MHz divides the 10 MHz bit clock exactly (6 clks per bit, 3 per half bit), so the model has no edge jitter at all: every edge is on a 16.67 ns clock grid and all edge spacings are exact multiples of 50 ns. Real jitter would come from the clock source and the external line driver, which this model does not include. So there is nothing to compare to the Clause 14 jitter tolerance beyond the one 16.67 ns quantisation of the clock itself, and that quantisation is already inside the 50 ns half-bit grid.

## Limits, stated plainly

- The model drives digital +/-/0 logic levels. Clause 14 also specifies analog levels, templates, return loss and pre-emphasis; those need a line driver and a transformer and are not modelled.
- TP_IDL is checked against a duration, not the Clause 14 voltage-time template, which needs analog levels.
- The 16 ms link pulse period is accurate to the clock; the standard's tolerance is much wider.
- This page covers transmission. The receiver is `sw/firmware/ethernet_rx.pasm`, tested by `sw/tests/test_fw_ethernet_rx.py`.
- Not tested against a real NIC.

## Run

```sh
cd sw && python -m pytest tests/test_eth_e1.py -q -s          # about 90 s; the link pulse test is marked slow
ETH_PCAP_OUT=lyrebird-udp.pcap python -m pytest tests/test_eth_e1.py -q -k pcap
```
