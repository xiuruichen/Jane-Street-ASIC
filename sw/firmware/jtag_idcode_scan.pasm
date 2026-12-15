; JTAG chain scan: resets the TAPs, then shifts the data registers and returns every device's IDCODE
; or a marker for a device that has none (bypass), with no help from the host.
;
; Instructions : 37 (of 256)
; Engines/pins : 1 engine. TMS = P0, TDI = P1, TCK = P2 (set group, push-pull), TDO = P8 (in_base, jmp_pin).
; Protocol     : IEEE 1149.1. 5 clocks with TMS = 1 reach Test-Logic-Reset (every device then selects IDCODE, or
;                BYPASS when it has no IDCODE register), then Run-Test/Idle, Select-DR, Capture-DR and Shift-DR.
;                TDI is held at 1. The firmware reads TDO before each rising TCK edge: a first bit of 0 is a
;                1-bit bypass register (a device without IDCODE; reported as a 0 word); a first bit of 1
;                starts a 32-bit IDCODE, LSB first. A word of all ones is what the 1s fed through the whole
;                chain return, so it ends the scan. TMS = 1 for five clocks then leaves the TAPs in reset.
; Host         : TX: any word starts one scan. RX: one word per device in chain order starting at the
;                device nearest TDO (0 for a bypass device), then 0xFFFFFFFF. A chain of up to
;                64 devices is limited only by the RX ring.
; Timing       : tick = 4 clks (div 4). In the 32-bit IDCODE shift loop TCK is low 3 ticks and high 3 ticks (12 + 12 clks):
;                2.5 MHz at 60 MHz.
; Oracle       : sigrok-cli jtag (states and the DR TDO bitstring) plus a chain model in the test with a full
;                16-state TAP controller per device (self-written from IEEE 1149.1, labelled so).
; Spec         : IEEE 1149.1 (JTAG), TAP controller state diagram.
.define DIV 4

.config {
    set_base=0 set_count=3
    in_base=8 jmp_pin=8
    in_shift_right=1
    div=DIV
}
    set pins, 0
    set pindirs, 7
.wrap_target
    pull block
    set y, 4                        ; Test-Logic-Reset: five clocks with TMS = 1
reset_tck:
    set pins, 1
    set pins, 5
    jmp y-- reset_tck
    set pins, 0                     ; TMS = 0: Run-Test/Idle
    set pins, 4
    set pins, 1                     ; TMS = 1: Select-DR
    set pins, 5
    set pins, 0                     ; TMS = 0: Capture-DR
    set pins, 4
    set pins, 0                     ; TMS = 0: Shift-DR (TDO now shows bit 0 of the first device)
    set pins, 4
device:
    set pins, 2 [1]                 ; TCK low, TDI = 1
    in pins, 1                      ; TDO as it is at the rising edge
    set pins, 6 [1]                 ; TCK high: every register shifts
    jmp pin idcode
    mov isr, null                   ; a bypass register: report 0
    push block
    jmp device
idcode:
    set y, 30                       ; 31 more bits
id_bit:
    set pins, 2 [1]
    in pins, 1
    set pins, 6 [1]
    jmp y-- id_bit
    mov x, ~isr
    jmp !x done                     ; all ones: nothing left in the chain
    push block
    jmp device
done:
    push block                      ; 0xFFFFFFFF ends the list
    set y, 4                        ; leave the devices in Test-Logic-Reset
exit_tck:
    set pins, 1
    set pins, 5
    jmp y-- exit_tck
    set pins, 0
.wrap
