; BiSS-C sensor-data reader (master side). One frame per host trigger: two MA clocks, ACK, optional
; processing-time clocks, START, 22 data bits (CDS, 13 position bits, nE, nW, 6 CRC bits), then the encoder timeout.
;
; Instructions : 40 (of 256)
; Engines/pins : 1 engine. MA = P0 (SET PINS, output, idle high). SL = P8 (input, in_base = 8).
; Protocol     : each frame starts with two MA clocks. The encoder pulls SL low after the second rising edge (ACK).
;                While SL stays low the master keeps clocking (processing-time request, at most 8 extra clocks).
;                The first clock on which SL is high is the START bit. Then 22 bits follow, one per clock, MSB
;                first: CDS, 13 position bits, nE, nW, 6 CRC bits (sent inverted). The master then holds MA low
;                while the encoder holds SL low for its timeout (the master waits at most 200 us), then MA goes
;                high again for the next frame.
;                CRC6 is not checked in firmware. The host checks it (CRC6 over position, nE, nW; see the test).
; Host         : one TX word per frame (value ignored). One RX word per frame: 23 frame bits right aligned,
;                START in bit 22, CDS in bit 21, position in bits 20..8, nE in bit 7, nW in bit 6, CRC6 in bits 5..0.
;                0xFFFFFFFF = no ACK, or no START within the processing budget.
; Timing       : tick = 1 us (div 60). One MA clock is 4 us (2 low, 2 high), about 250 kHz. Each data bit is read
;                2 us after its rising edge.
; Oracle       : self-oracle. BissEncoder model in the test, written from the BiSS-C frame description (TI TIDUE73B
;                section 2.3.1): ACK on the second rising edge, START after processing time, data valid 0.3 us after
;                each rising edge, SL low for the timeout. No sigrok decoder exists for BiSS-C.
; Spec         : BiSS-C frame order and timeout from TI TIDUE73B section 2.3.1. CRC6 polynomial x^6 + x + 1 (0x43)
;                from TI TIDUE73B table 1-1. The CRC coverage (position, nE, nW), seed 0 and inversion are
;                assumptions of this model, not checked against a published worked vector.
.config {
    div=60
    set_base=0 set_count=1
    in_base=8
    in_shift_right=0
    autopush=0
}
    set pindirs, 1
    set pins, 1
top:
    pull block                      ; host trigger, value ignored
    mov isr, null                   ; frame bits are shifted into the ISR
    set pins, 0 [1]                 ; clock 1 (falling)
    set pins, 1 [1]                 ; rising edge 1
    set pins, 0 [1]                 ; clock 2 (falling)
    set pins, 1 [1]                 ; rising edge 2: the encoder pulls SL low (ACK)
    mov x, pins
    and x, 1
    jmp !x acked                    ; SL low = ACK
    jmp noframe
acked:
    set y, 8                        ; processing budget: at most 8 more clocks
wst:
    set pins, 0 [1]
    set pins, 1 [1]
    mov x, pins
    and x, 1
    jmp x-- started                 ; SL high: START bit
    jmp y-- wst
    jmp noframe
started:
    set x, 1
    in x, 1                         ; START bit
    set y, 21                       ; 22 more bits: CDS, 13 position, nE, nW, 6 CRC
dat:
    set pins, 0 [1]
    set pins, 1 [1]
    in pins, 1                      ; data bit, sampled 2 us after the rising edge
    jmp y-- dat
    set pins, 0                     ; MA low during the encoder timeout
    push block                      ; 23 bits, START in bit 22
    setr tmr, 200
tw:
    mov x, pins
    and x, 1
    jmp x-- done                    ; SL high: encoder timeout over
    jmp tmr_z done
    jmp tw
done:
    set pins, 1                     ; MA idle high for the next frame
    jmp top
noframe:
    mov isr, ~null                  ; marker word 0xFFFFFFFF
    push block
    jmp top
