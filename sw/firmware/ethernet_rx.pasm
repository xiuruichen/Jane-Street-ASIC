; 10BASE-T receiver: finds the start-frame delimiter, captures the frame bytes through the RX line decoder and
; reports whether the Ethernet FCS (CRC-32) checks out.
;
; Instructions : 32 (of 256)
; Engines/pins : 1 engine, input only. P8 / P9 = the differential line receiver outputs (10 = +V, 01 = -V,
;                00 = idle), in_base = 8 with the RX decoder in differential mode.
; Protocol     : IEEE 802.3 clause 14 / clause 7: Manchester coded 10 Mbit/s. 7 octets of 0x55 and the SFD 0xD5
;                (LSB first) precede the frame; the frame is destination, source, type, payload, FCS. The line goes
;                back to idle (both inputs low) after the last bit.
;                The divider runs at 3 clks per tick (2 slots per 100 ns bit) and resynchronises on every line
;                edge (CFG RESYNC, centred rule of 2026-12-12); the tick then lands 1 clk after the edge, so slots of 2, 3 and 4 clks
;                are all sampled inside themselves: tested at +-100, +-1000 and +-150000 ppm at the real rate (positive
;                ppm = a slow transmitter) and in both directions at half rate. Limit: the decoder aligns on the first
;                slot that is not idle, so a frame whose first preamble bit is lost (odd count) or whose P/N inputs
;                are swapped is lost whole (see docs/protocols.md). The SFD is found by MATCH on the newest
;                16 bits (0xD5 after 0x55), two decoded bits per pass of a 4-tick loop. The CRC unit taps the decoded
;                bits at DECODE time, not when IN LINE reads them, so it is enabled during the preamble and reset
;                by the pass that completes the SFD: that reset lands in the same tick as the first frame bit is
;                decoded and just before it takes effect (a reset after the SFD match, one instruction later, loses
;                that first bit and CRC_OK never comes true). CRC_OK at the end of the frame proves the FCS.
;                Limit: the SFD must end on an even decoded-bit position (a standard 56-bit preamble does).
; Host         : RX words per frame: the frame bytes (including the FCS), 32 bits per word, first byte in the low
;                byte (little-endian); then the last partial word, its valid bytes at the TOP (shifted in from
;                the right), or 0 if the length is a multiple of 4; then the byte count; then 1 if the FCS
;                was good, 0 if not.
; Timing       : 60 MHz clock, 6 clks per bit.
; Oracle       : a frame built by scapy (independent of the firmware) and binascii.crc32 for the FCS; the 10BASE-T
;                transmit firmware as a second, independent source of the waveform (see test_fw_ethernet_rx.py).
; Spec         : IEEE 802.3 (10BASE-T).
.define DIV 3

.config {
    div=DIV in_base=8
    in_shift_right=1
    resync=1
    crc_a=CRC32_ETH
}
    setr matchv, 0xD555
    setr matchm, 0xFFFF
.wrap_target
hunt:
    cfg coder_rx mode=manch diff idle    ; decoder off: the next enable starts it hunting again
    crc enable                      ; taps the preamble too; it is reset the moment the SFD is seen
    cfg coder_rx mode=manch diff idle en ; hunts through idle slots (p = 1) until the first half of the first preamble bit (p = 0)
    mov isr, null
    set x, 0
sfd:
    jmp lrx_avail pair              ; bits are arriving: take two
    jmp sfd
pair:
    in line, 2                      ; two decoded bits per four ticks: 0x55 ... 0x55 0xD5, LSB first
    crc reset                       ; every pass: the pass that completes the SFD resets the CRC before the first frame bit is decoded
    jmp !match sfd
    mov isr, null
    set y, 3
poll:
    jmp rx_both_low end
    jmp lrx_avail take
    jmp poll
take:
    in line, 8                      ; one byte, first bit in the low bit
    add x, 1
    jmp y-- poll
    push block                      ; four bytes: one word
    set y, 3
    jmp poll
end:
    jmp lrx_avail take              ; a byte that was still buffered when the line went idle
    set y, 1
    jmp crc_ok report
    set y, 0
report:
    push block                      ; the partial word (0 if none)
    mov isr, x
    push block                      ; the byte count
    mov isr, y
    push block                      ; 1 = FCS good
.wrap
