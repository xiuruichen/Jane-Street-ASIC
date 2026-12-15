; Instructions : 236 (of 256)
; Engines/pins : 1 engine. RXD = P8 (transceiver output, 0 = dominant), TXD = P0 (push-pull, 0 = dominant).
;                P13 carries the CRC feed (see below) and is not connected to anything on the bus.
; Timing       : 500 kbit/s, 120 clks per bit at 60 MHz, tick = 3 clks, 40 ticks per bit, sample point 60 %.
; Oracle       : an independent Python CAN transmitter on a wired-AND bus (it samples the ACK slot at 75 % of the bit),
;                sigrok-cli can on the resolved bus, independent destuffer and CRC-15 (test_fw_can_ack_node.py).
; Spec         : ISO 11898-1 classical base and extended frames, section on bit stuffing, CRC and acknowledgement.
;
; CAN node that acknowledges every frame it receives correctly. It does not send frames and does not send error
; frames: a frame with a stuff error or a wrong CRC is not acknowledged and is skipped.
;
; What it does, bit by bit (every path takes 40 ticks from one sample to the next, the only variable part is the
; resynchronisation):
;  * Hard synchronisation on the SOF edge, and again on every recessive-to-dominant edge that falls in the window
;    of the expected edge (as in can_rx.pasm). The first sample is taken 24 ticks (60 %) after the edge.
;  * Destuffing in firmware. X counts how many more equal bits are allowed (4 after the first bit of a run, 0 after
;    the fifth). The loop exists in two copies, "previous bit was 0" and "previous bit was 1", so no register holds
;    the previous level. A bit that differs when X = 0 is a stuff bit and is dropped. A bit that equals the previous
;    one when X = 0 is a stuff error: the frame is abandoned.
;  * CRC-15 on the hardware CRC unit. Every destuffed bit goes to OUT LINE; the TX line coder is enabled only so that
;    the buffer drains (to P13) and the CRC unit taps the bit as it enters the buffer, in wire order, SOF to the last
;    CRC bit. The CRC register is then 0 exactly when the received CRC sequence is right (CRC_OK, residue 0).
;  * Field boundaries from ISR: the destuffed bits are shifted into ISR and ISR's bit count is the field counter.
;    "IN NULL,n" before a field presets the count so that ISR_FULL (JMP ISRF) fires at the end of the field.
;    Fields: SOF..IDE (14 bits), header rest (5 bits base, 25 bits extended: r0, DLC, and for extended the second
;    identifier part, RTR, r1), data (8 bits per byte, min(DLC,8) bytes, none for a remote frame), CRC (15 bits).
;    Stage A reads RTR (base) and IDE; stage H reads RTR (extended) and DLC; D counts bytes; C is the CRC field.
;  * Acknowledge. After the last CRC bit: if the CRC is wrong, nothing. If the run of equal bits ended exactly on
;    that bit a stuff bit follows before the CRC delimiter, so everything moves one bit later. Dominant is driven
;    on TXD from the start of the ACK slot, one bit after the sample point of the CRC delimiter, and released at the
;    start of the ACK delimiter. Then the node waits for 7 recessive bit times (inside EOF) and for the next SOF.
;
; Limits : base and extended data and remote frames. DLC above 8 is 8 data bytes. No error frames, no overload frames,
;          no arbitration (listen and acknowledge only).
; Tolerance: the bit-clock error band on the worst stuffed frame is about -2.3 % to +2.1 % (positive = slow
;          transmitter), tested to +-2 % against the +-1.58 % of the CAN 2.0 oscillator budget. The ACK starts 1 tick
;          (3 clks) after the start of the ACK slot and ends 3 clks after its end at nominal rate.
; Hardware : the RX line coder is not used: its stuffing (stuff_len) only stuffs after a run of ones, CAN stuffs after
;          five equal bits of either level, so the destuffing is firmware (X counts the run).
.define TICKS 40

.config {
    in_base=8 jmp_pin=8
    in_shift_right=0 out_shift_right=1
    push_thresh=32
    set_base=0 set_count=1
    out_base=13 out_count=1
    baud=500000 ticks_per_bit=TICKS
    crc_a=CRC15_CAN
}

; One copy of the bit loop for one frame field. Labels end in the field name. The sample instruction (JMP PIN) runs
; at tick 0 of the bit; the destuffed data bit is in ISR bit 0 at tick 3; the field boundary (ISRF) is tested at
; tick 6, so a boundary handler starts at tick 7.
.macro STAGE S
s1_\S:                              ; previous bit was recessive
    jmp pin same1_\S
diff0_\S:                           ; a 0 after a recessive run
    jmp !x stuff0_\S                ; X = 0: five equal bits before, so this 0 is a stuff bit
    set x, 4
d0_\S:                              ; data bit 0
    in pins, 1
    mov osr, isr
    out line, 1                     ; feeds the CRC unit
    jmp isrf bnd0_\S
free0_\S:                           ; dominant: free-running bit clock, next sample at tick 40
    nop [13]
    jmp s0_\S [18]
stuff0_\S:
    set x, 4 [3]
    jmp free0_\S
same1_\S:                           ; a 1 after a recessive run
    jmp !x rxerr                    ; sixth equal bit
    jmp x-- d1_\S
s0_\S:                              ; previous bit was dominant
    jmp pin diff1_\S
    jmp !x rxerr
    jmp x-- d0_\S
diff1_\S:                           ; a 1 after a dominant run
    jmp !x stuff1_\S
    set x, 4
d1_\S:                              ; data bit 1
    in pins, 1
    mov osr, isr
    out line, 1
    jmp isrf bnd1_\S
w1_\S:                              ; recessive: look for the next falling edge (hard synchronisation)
    setr tmr, 20
    wait 0 pin 0 timeout late1_\S   ; tick 8; the edge is expected at tick 16, the window ends at tick 28
    jmp s1_\S [22]                  ; edge seen: next sample 24 ticks (60 %) after it
late1_\S:
    jmp s1_\S [10]                  ; no edge: free run, next sample at tick 40
stuff1_\S:
    set x, 4 [3]
    jmp w1_\S
.endm

; Stage A boundary: 14 bits done (SOF to IDE). ISR[1:0] = RTR (base) or SRR (extended), IDE.
.macro BNDA me, nxt
\me:
    jtab tab\@, 0, 2
tab\@:
    jmp base\@                      ; 00 base data frame
    jmp ext\@                       ; 01
    jmp rtr\@                       ; 10 base remote frame
    jmp ext\@                       ; 11 extended frame
base\@:
    set y, 0
    mov isr, null
    in null, 27                     ; 5 more bits: r0, DLC
    jmp \nxt [27]
ext\@:
    set y, 0
    mov isr, null
    in null, 7                      ; 25 more bits
    jmp \nxt [27]
rtr\@:
    set y, 1                        ; remote frame: no data bytes
    mov isr, null
    in null, 27
    jmp \nxt [27]
.endm

; Stage H boundary: header rest done. ISR[3:0] = DLC, ISR[6] = RTR (extended); Y = 1 for a base remote frame.
.macro BNDH me, nd, nc
\me:
    setr matchm, 0x40
    setr matchv, 0x40
    jmp match rtra\@
    jmp y-- rtrb\@
    mov y, isr
    and y, 15
    setr matchm, 8
    setr matchv, 8
    jmp match ge8\@                 ; DLC 8 to 15 means 8 bytes
    jmp !y toc\@
    nop
tod\@:
    mov isr, null
    in null, 24                     ; first data byte: 8 more bits
    jmp \nd [19]
ge8\@:
    set y, 8
    jmp tod\@
toc\@:
    mov isr, null
    in null, 17                     ; CRC: 15 more bits
    jmp \nc [20]
rtra\@:
    nop
rtrb\@:
    mov isr, null
    in null, 17
    jmp \nc [26]
.endm

; Stage D boundary: one data byte done, Y bytes were left.
.macro BNDD me, nd, nc
\me:
    sub y, 1
    jmp !y toc\@
    mov isr, null
    in null, 24
    jmp \nd [28]
toc\@:
    mov isr, null
    in null, 17
    jmp \nc [28]
.endm

    set pins, 1
    set pindirs, 1
    cfg coder_tx mode=nrz idle en
    crc enable
idle:
    setr tmr, 280                   ; 7 recessive bit times (inside the EOF)
quiet:
    jmp !pin idle
    jmp tmr_z found
    jmp quiet
found:
    wait 0 pin 0                    ; SOF
    crc reset
    mov isr, null
    in null, 18                     ; 14 bits to IDE
    set x, 4
    set y, 0
    jmp s1_A [17]                   ; first sample 24 ticks after the edge
rxerr:
    jmp idle

    STAGE A
    STAGE H
    STAGE D
    STAGE C
    BNDA bnd0_A, s0_H
    BNDA bnd1_A, s1_H
    BNDH bnd0_H, s0_D, s0_C
    BNDH bnd1_H, s1_D, s1_C
    BNDD bnd0_D, s0_D, s0_C
    BNDD bnd1_D, s1_D, s1_C

; Stage C boundary: the 15 CRC bits are in, tick 7. The CRC delimiter starts at tick 16, the ACK slot at tick 56
; (96 if a stuff bit comes first) and the ACK delimiter 40 ticks later.
bnd0_C:
bnd1_C:
    jmp !crc_ok idle                ; wrong CRC: no ACK
    jmp !x late_ack                 ; X = 0: a stuff bit follows the last CRC bit
    nop [31]                        ; tick 9 to 41
    nop [14]                        ; to 56
ack:
    set pins, 0 [31]                ; dominant for the ACK slot (40 ticks)
    nop [7]
    set pins, 1
    jmp idle
late_ack:
    nop [31]
    nop [31]
    nop [21]
    jmp ack
