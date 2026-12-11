; MIDI 1.0 transmitter with running status.
;
; Instructions : 32 (of 256)
; Engines/pins : 1 engine. MIDI out = PIN (default P14) from the TX line coder
;                (31250 baud, 8N1, idle high; electrically the 5 mA current loop
;                is outside the chip).
; Host         : one word per MIDI byte: bits 7:0 = the byte, bit 8 set on a
;                status byte (so the firmware needs no length tables).
; Logic        : a channel status byte (0x80-0xEF) equal to the running status is
;                dropped (running status compression); system common (0xF0-0xF7)
;                cancels the running status; real-time bytes (0xF8-0xFF) are always
;                sent and leave it unchanged. Data bytes are always sent.
; Timing       : one tick per bit (div = fclk / 31250 = 1920 clks, 32 us). A byte is
;                320 us on the wire; the 8 to 20 instructions per byte cost one tick
;                each, so a byte takes up to 20 ticks (640 us) and the line idles
;                between bytes (asynchronous framing allows any gap).
; Oracle       : sigrok-cli uart (31250 8N1) + midi decoder stacked on it.
;                Spec: MIDI 1.0 Detailed Specification (MIDI Manufacturers Assn).
.define PIN 14
.define FCLK 60000000

.config {
    out_base=PIN out_count=1
    set_base=PIN set_count=1
    baud=31250 fclk=FCLK
    out_shift_right=1
}
    set pins, 1
    set pindirs, 1
    cfg coder_tx mode=nrz idle en
    set y, 0                        ; running status: none
.wrap_target
    pull block
    mov x, osr
    and x, 0x100
    jmp !x send                     ; data byte: always sent
    mov x, osr
    and x, 0xF8
    xor x, 0xF8
    jmp !x send                     ; real-time (0xF8-0xFF): send, status unchanged
    mov x, osr
    and x, 0xF0
    xor x, 0xF0
    jmp !x syscom                   ; system common (0xF0-0xF7)
    mov x, osr
    and x, 0xFF
    jmp x!=y newst                  ; channel status
    jmp skip                        ; same as the running status: omit it
newst:
    mov y, x
    jmp send
syscom:
    set y, 0                        ; cancels the running status
send:
    mov isr, null
    in null, 1                      ; frame: start bit 0 + the byte
    in osr, 8
    in null, 23
    mov osr, isr
    out line, 9
    mov osr, ~null
    out line, 1                     ; stop bit
skip:
    nop                             ; wrap target for the dropped-status path
.wrap
