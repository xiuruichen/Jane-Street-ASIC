; Aosong AM2302 / DHT22 temperature and humidity sensor reader (single-wire, bidirectional).
;
; Instructions : 32 (of 256)
; Engines/pins : 1 engine. DATA = P0, open drain through PINDIRS (the pin value stays 0), read back
;                with IN PINS / WAIT PIN (in_base = jmp_pin = 0). An external pull-up makes the high level.
; Protocol     : the host pulls DATA low for 1 ms, releases it; the sensor answers with 80 us low and
;                80 us high, then sends 40 bits MSB first: each bit is 50 us low and then a high of
;                about 26 us (0) or 70 us (1). Bytes: humidity high/low, temperature high/low (tenths,
;                sign in bit 15 of the temperature), checksum = low 8 bits of the sum of the four.
; Host         : TX: any word starts one reading. RX: two words per reading: the first 32 data bits
;                (humidity << 16 | temperature) and then the checksum byte. A sensor that does not
;                answer or a bit that does not fit in time gives 0xFFFFFFFF twice. The host adds
;                up the four bytes and compares them with the checksum word.
; Timing       : tick = 1 us. Start low 1.000 ms (data sheet: at least 0.8 ms for AM2302, up to 20 ms);
;                the sensor must pull low within 100 us after the release, each response phase has
;                a 120 us timeout; a bit is a 1 when the high lasts more than 48 us (0 is 26 to 28 us,
;                1 is 70 us); a bit that is still high after 120 us aborts.
; Oracle       : sigrok-cli am230x on the bus trace (humidity, temperature, checksum decoded) and a
;                sensor pin model in the test (self-model, written from the data sheet).
; Spec         : Aosong AM2302 (DHT22) data sheet, single-bus communication.
.config {
    set_base=0 set_count=1
    in_base=0 jmp_pin=0
    in_shift_right=0
    autopush=1 push_thresh=32
    div=60
}
    set pins, 0                     ; the pin value stays 0: PINDIRS decides low or released
.wrap_target
start:
    pull block
    mov isr, null
    set pindirs, 1                  ; start: pull DATA low
    set x, 249
hold:
    nop [2]                         ; 4 ticks per pass, 250 passes = 1000 us
    jmp x-- hold
    set pindirs, 0                  ; release
    setr tmr, 100
    wait 0 pin 0 timeout fail       ; response low
    setr tmr, 120
    wait 1 pin 0 timeout fail       ; response high
    setr tmr, 120
    wait 0 pin 0 timeout fail       ; the first bit starts with its low phase
    set y, 39
bit:
    setr tmr, 120
    wait 1 pin 0 timeout fail       ; the 50 us low phase ends
    setr tmr, 48
    wait 0 pin 0 timeout one        ; falls within 48 us: a 0
    set x, 0
    jmp got
one:
    setr tmr, 120
    wait 0 pin 0 timeout fail       ; a 1 ends within 120 us
    set x, 1
got:
    in x, 1                         ; autopush after the 32nd bit
    jmp y-- bit
    push block                      ; the last 8 bits: the checksum byte
    jmp start
fail:
    mov isr, ~null
    push block
    mov isr, ~null
    push block
.wrap
