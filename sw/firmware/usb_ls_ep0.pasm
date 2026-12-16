; Instructions : 256 (of 256)
; Engines/pins : 1 engine. D- = P0, D+ = P1.
; Timing       : 1.5 Mbit/s low speed at 60 MHz (40 clks per bit), NRZI with stuffing.
; Oracle       : USB host stimulus, exact response interval, sigrok-cli usb_signalling and usb_packet (test_fw_usb_ls.py).
; Spec         : USB 2.0 chapters 7 to 9
;
; USB low-speed endpoint-zero transport at 60 MHz. P0 = D-, P1 = D+.
; An external D- pull-up supplies idle J. The firmware releases both pins
; except while replying. The SPI host implements the control request policy.
; RX: two little-endian words per accepted 8-byte SETUP payload.
; TX: one header 0x80 | (DATAx_PID << 8) | (byte_count << 16), followed by
; one word per payload byte. Queue the entire response before the IN token.
; No queued response produces NAK; 0x1e80 sends STALL. ACK_IRQ is set when
; the bus host acknowledges an IN data packet; SENT_IRQ is set after each data packet is sent. Address defaults to 0; while the bus is
; idle, the SPI host may write MATCHV with SETR after a completed SET_ADDRESS.
.define USB_ADDR 0
.define RESET_IRQ 0
.define ACK_IRQ 1
.define SENT_IRQ 4
.define FAST_DIV 2             ; system-clock-rate divider (2 is the divider minimum since the pipelined-fetch ruling)
.define RESET_TICKS (600 / FAST_DIV)   ; TMR counts engine ticks: keep the reset threshold at 10 us
.define DM 0
.define BIT_TICKS 40
.define SETUP 0x2d80
.define IN_TOKEN 0x6980
.define OUT_TOKEN 0xe180
.define DATA0 0xc380
.define DATA1 0x4b80
.define ACK 0xd280
.define NAK 0x5a80
.define STALL 0x1e80
.config {
    div=BIT_TICKS in_base=DM out_base=DM out_count=2 resync=1
    in_shift_right=true out_shift_right=true crc_a=CRC5_USB crc_b=CRC16_USB
}

.macro arm_rx bank
    setr div, FAST_DIV
    cfg crc_ctl bank=\bank
    crc reset
    cfg coder_rx mode=nrzi idle diff stuff=6 en
    wait 1 pin 0
.endm

; WAIT completes in the first K slot (t=0). SYNC and the accepted PIDs
; take exactly 16 slots. Enable CRC on t=16, before that slot's RX sample.
; Poll for SE0 before reading multi-bit chunks.
.macro prefix bad, short
    jmp rx_both_low \bad [1]     ; t=1, 3, 5, 7, 9
    jmp rx_both_low \bad [1]
    jmp rx_both_low \bad [1]
    jmp rx_both_low \bad [1]
    jmp rx_both_low \bad [1]
    in line, 8                   ; t=11
    jmp rx_both_low \bad [1]
    jmp rx_both_low \bad [1]
    crc enable                   ; t=16
    jmp rx_both_low \short [1]
    jmp rx_both_low \short [1]
    jmp rx_both_low \short
    in line, 8                   ; t=22
    jmp rx_both_low \bad
    in null, 16                  ; PID and SYNC in ISR[15:0]
.endm

.macro chunk ticks
    set y, \ticks
\@wait:
    jmp rx_both_low bad_packet
    jmp y-- \@wait
    jmp rx_both_low bad_packet
    in line, 16
    jmp rx_both_low bad_packet
.endm

; Hunt for the leading SE0 slot. Poll at least every second slot (a two-slot EOP
; cannot pass between polls) and in two of every three slots, so the SE0 is seen
; within about one bit time of its start: the handshake turnaround counts from the
; end of the EOP. X bounds the hunt; the caller loads it, and on a found SE0 the
; remaining count tells the paths apart (SETUP data: 32 to 63, status: 0 to 31).
.macro eop done
\@wait:
    jmp rx_both_low \done
    jmp rx_both_low \done
    jmp x-- \@wait
    jmp bad_packet
.endm

; Switch to system-clock ticks once SE0 has stopped the receiver. OSR, X
; and Y are left untouched by the length and CRC checks.
.macro stop_rx
    setr div, FAST_DIV
    crc disable
    jmp stuff_err bad_fast
    cfg coder_rx mode=nrzi idle diff stuff=6
.endm

.macro check_count bits
    ; Test availability before every IN so truncated packets cannot stall.
    ; TMR decrements every clk; each accepted bit costs exactly four clks.
    setr tmr, \bits * 4 - 2     ; zero before the TMR_Z check on the last bit
\@next:
    jmp lrx_avail \@read
    jmp bad_fast
\@read:
    in line, 1
    jmp tmr_z \@end
    jmp \@next
\@end:
    jmp lrx_avail bad_fast
.endm

;
; Tail: exactly 8 bits (token) or 16 bits (DATA CRC) must remain in the line buffer. Four bits per
; pass (2.5 instructions executed per bit instead of 4) because this is the critical path to the
; follow-up DATA packet (token) and to the handshake (DATA CRC) at the divider-2 fallback. TMR
; counts the ticks of the passes (10 per pass, minus 2: 18 for 8 bits, 38 for 16 bits).
.macro check_tail_token tmrval
    stop_rx
    jmp !crc_ok bad_fast
    setr tmr, \tmrval
\@next:
    jmp lrx_avail \@r0
    jmp bad_fast
\@r0:
    in line, 1
    jmp lrx_avail \@r1
    jmp bad_fast
\@r1:
    in line, 1
    jmp lrx_avail \@r2
    jmp bad_fast
\@r2:
    in line, 1
    jmp lrx_avail \@r3
    jmp bad_fast
\@r3:
    in line, 1
    jmp tmr_z \@end
    jmp \@next
\@end:
    jmp lrx_avail bad_fast
.endm

; 16 CRC bits and nothing after them, 8 bits per pass (2.25 instructions executed per bit).
; The CRC unit stays enabled: the reply restarts it, and arm_rx resets it.
.macro check_tail_crc
    setr div, FAST_DIV
    jmp stuff_err bad_fast
    cfg coder_rx mode=nrzi idle diff stuff=6
    jmp !crc_ok bad_fast
    setr tmr, 34                 ; 18 ticks per pass, minus 2
\@next:
    jmp lrx_avail \@r0
    jmp bad_fast
\@r0:
    in line, 1
    jmp lrx_avail \@r1
    jmp bad_fast
\@r1:
    in line, 1
    jmp lrx_avail \@r2
    jmp bad_fast
\@r2:
    in line, 1
    jmp lrx_avail \@r3
    jmp bad_fast
\@r3:
    in line, 1
    jmp lrx_avail \@r4
    jmp bad_fast
\@r4:
    in line, 1
    jmp lrx_avail \@r5
    jmp bad_fast
\@r5:
    in line, 1
    jmp lrx_avail \@r6
    jmp bad_fast
\@r6:
    in line, 1
    jmp lrx_avail \@r7
    jmp bad_fast
\@r7:
    in line, 1
    jmp tmr_z \@end
    jmp \@next
\@end:
    jmp lrx_avail bad_fast
.endm

.macro check_tail bits
    stop_rx
    jmp !crc_ok bad_fast
    check_count \bits
.endm

; A reply's buffer is primed at system-clock speed. Start it at USB speed
; at least two bit times after the host's EOP J starts. Queue SE0 before
; the buffer drains, including any pending stuffed bit, then one J slot.
.macro start_reply
    wait 1 pin 0
    setr div, BIT_TICKS
    cfg coder_tx mode=nrzi idle diff stuff=6 en
.endm

.macro end_reply
    cfg line_force en
\@drain:
    jmp !ltx_empty \@drain
    cfg line_force en p
    setr div, FAST_DIV                  ; after one J slot, rearm RX at system-clock speed
    cfg coder_tx mode=nrzi idle diff stuff=6
    cfg line_force 0
.endm

    setr matchm, 0x07ff         ; address and endpoint in the low 11 token bits
    setr matchv, USB_ADDR
listen:
    set x, 0
listen_armed:
    arm_rx a
    setr div, BIT_TICKS
    wait 0 pin 0
    prefix bad_packet, short_token
    mov osr, isr                 ; save SYNC/PID across token body/CRC
    jmp rx_both_low bad_packet [1]
    jmp rx_both_low bad_packet [1]
    jmp rx_both_low bad_packet
    in line, 8                   ; at least 8 destuffed token bits are available
    ; A token has 16 body bits, at most three stuff slots, then SE0. Check
    ; each slot so SETUP/OUT can rearm before the minimum interpacket gap.
    jmp rx_both_low bad_packet  ; t=32: any earlier EOP means a short token
    jmp rx_both_low token_end   ; t=33, first possible complete token
    jmp rx_both_low token_end
    jmp rx_both_low token_end
    jmp rx_both_low token_end
    jmp rx_both_low token_end
    jmp bad_packet
token_end:
    check_tail_token 18
    jmp !match bad_fast
    mov y, osr
    set x, SETUP
    jmp x!=y try_in
    set x, 1
    jmp follow_up
try_in:
    set x, IN_TOKEN
    jmp x!=y try_out
    jmp send_in
try_out:
    set x, OUT_TOKEN
    jmp x!=y bad_fast
    set x, 0

follow_up:
    arm_rx b
    setr tmr, 32
    setr div, BIT_TICKS
    wait 0 pin 0 timeout bad_packet
    prefix bad_packet, bad_packet
    jmp rx_both_low bad_packet
    jmp !x status_data
    jmp rx_both_low bad_packet
    mov y, isr
    jmp rx_both_low bad_packet
    set x, DATA0
    jmp rx_both_low bad_packet
    jmp x!=y bad_packet
    set x, 63                    ; EOP hunt bound, 32 to 63 marks the SETUP data stage
    chunk 1                      ; t=40: first two bytes
    chunk 6                      ; t=58: next two bytes
    mov osr, isr
    chunk 6                      ; t=78: next two bytes
    chunk 5                      ; t=94: last two bytes
    mov y, isr
; EOP hunt (shared with the status stage). Exhaustion falls into bad_packet.
hunt:
    jmp rx_both_low crc_tail
    jmp rx_both_low crc_tail
    jmp x-- hunt

bad_packet:
    setr div, FAST_DIV
bad_fast:
    crc disable
    cfg coder_rx mode=nrzi idle diff stuff=6
flush:
    jmp lrx_avail discard
    wait 0 pin 1                 ; D+ low, then D- high: wait for idle J
    setr tmr, RESET_TICKS        ; 10 us (600 clks) distinguishes reset from EOP
    wait 1 pin 0 timeout bus_reset
    jmp listen
discard:
    in line, 1
    jmp flush
bus_reset:
    setr matchv, USB_ADDR
    irq set RESET_IRQ            ; tell the SPI host to discard endpoint state
    wait 1 pin 0
    jmp listen

status_data:
    mov y, isr
    set x, DATA1
    jmp x!=y bad_packet
    set x, 31                    ; EOP hunt bound, 0 to 31 marks the status stage
    jmp hunt

; The 16 CRC bits, and nothing after them. This is the critical path to the
; handshake: everything that can wait until the reply is on the wire does.
crc_tail:
    check_tail_crc
    and x, 32
    jmp !x status_ack            ; OUT status stage: nothing to deliver
    mov isr, osr                 ; SETUP: the first word waits in ISR, the second in Y
    set x, ACK                   ; X stays nonzero: the reply window delivers the words
    mov osr, x
ack_go:
    out line, 16
    start_reply
    crc disable                  ; the CRC tail left it running; the next token must start with it off
    jmp !x reply_end
    push noblock                 ; delivered while the ACK is on the wire
    mov isr, y
    push noblock
    set x, 0
reply_end:
    end_reply
    jmp !x listen
    irq set SENT_IRQ            ; tell the SPI host this DATA packet went out (ACK_IRQ follows if acknowledged)
    jmp listen_armed

status_ack:
    set y, ACK
    mov osr, y
    jmp ack_go

send_in:
    set x, 0
    pull noblock
    mov x, osr
    jmp !x send_nak
    set y, STALL
    jmp x!=y send_data
    set x, 0
    jmp handshake
send_data:
    out line, 16                 ; SYNC and DATA PID
    out x, 16                    ; payload byte count
    cfg crc_ctl bank=b
    crc reset
    crc enable
    start_reply
    jmp !x in_crc
in_byte:
    pull block
    out line, 8
    sub x, 1
    jmp !x in_crc
    jmp in_byte
in_crc:
    crc emit
    crc disable
    set x, 1                    ; only this path awaits an ACK from the bus host
    jmp reply_end

send_nak:
    set y, NAK
handshake:
    mov osr, y
    jmp ack_go

short_token:
    stop_rx
    jmp !x bad_fast
    check_count 8
    in null, 16
    mov x, isr
    set y, ACK
    jmp x!=y bad_fast
    irq set ACK_IRQ
    jmp listen
