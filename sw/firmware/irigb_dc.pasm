; IRIG-B DC level-shift (DCLS) time code transmitter: one bit per 1 ms tick on P14.
;
; Instructions : 2 (of 256)
; Engines/pins : 1 engine. Output on P14 (OUT group, 1 pin). Idle low.
; Protocol     : 100 symbols per second, 10 ms each. Logic 0 = high 2 ms then low 8 ms;
;                logic 1 = high 5 ms then low 5 ms; position identifier (P) = high 8 ms then
;                low 2 ms. Each symbol is 10 ticks of 1 ms.
; Host         : pushes 1000 ticks per second as 32-bit words, MSB first, one bit per tick.
;                The host expands each symbol to 10 tick bits (1 for high, 0 for low), so the
;                program only times the ticks. The host packs the time-of-year frame.
; Timing       : tick = 1 ms (baud=1000). Divider = fclk / 1000 = 60000 at 60 MHz.
; Oracle       : Python decoder written from IRIG 200 (DCLS) symbol widths (test_fw_irigb.py).
;                Spec: IRIG Standard 200 (time code formats), section on DC level shift.
;                Symbol widths are from the Wikipedia summary and are UNVERIFIED against the
;                standard text.
.define PIN 14
.define FCLK 60000000

.config {
    out_base=PIN out_count=1
    set_base=PIN set_count=1
    out_shift_right=0
    autopull=1 pull_thresh=32
    baud=1000 fclk=FCLK
}
    set pindirs, 1
.wrap_target
    out pins, 1                    ; one 1 ms tick: the next bit of the symbol stream
.wrap
