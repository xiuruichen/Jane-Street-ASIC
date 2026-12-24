; POCSAG 1200 baud paging transmitter (ITU-R M.584-2): one batch of preamble, sync and 16 codewords per run.
;
; Instructions : 18 (of 256)
; Engines/pins : 1 engine. DATA = P14 (OUT/SET base, line coder output, 1 = high, invert=0).
; Protocol     : 18 preamble words of 0xAAAAAAAA (576 bits), sync codeword 0x7CD215D8, then 16 codewords
;                (8 frames x 2). Codeword = 21 info bits, 10 BCH check bits, even parity bit.
;                Check bits = remainder of info * x^10 mod g, g = 0x769 (x^10+x^9+x^8+x^6+x^5+x^3+1).
; CRC          : bank A must be CrcConfig(10, 0x769, 0, False, False, 0, 0) (width 10, init 0, no reflection,
;                no xorout). The .config names a placeholder preset; the test loads the bank. The engine
;                absorbs the 21 info bits, then EMIT puts the check bits on the wire.
; Parity       : NOT computed by the engine. The host supplies it in each codeword word (see Host). Why: a
;                single width-11 bank cannot give both check bits and parity (measured: no degree-11 modulus
;                divides all codeword polynomials), and one CRC bank is active at a time, so a second pass
;                over the same line bits is impossible.
; Host         : word 1 = raw word count - 1; then the raw words (18 x 0xAAAAAAAA, then SYNC); then codeword
;                count - 1 (15); then one word per codeword: info21 << 11 | parity << 10.
; Timing       : 1 tick per bit (the line coder), so divider 50000 clks at 60 MHz = 1200 baud.
; Oracle       : multimon-ng POCSAG1200 on the pin trace (square wave at 22050 Hz), and an own deframer in
;                the test (BCH and parity checked, sharing no code with the firmware or the CRC unit).
;                CI install: git clone https://github.com/EliasOenal/multimon-ng at commit 4b396ad, then
;                cmake -DUSE_PULSEAUDIO=OFF -DUSE_X11=OFF -DUSE_ALSA=OFF -DUSE_LIBSNDFILE=OFF and make;
;                set LYREBIRD_MULTIMON to the built binary. Without it the oracle test skips.
.define PIN 14
.define BAUD 1200
.define FCLK 60000000
.config { out_base=PIN out_count=1  set_base=PIN set_count=1  baud=BAUD fclk=FCLK  out_shift_right=0  crc_a=CRC1_PARITY }
    set pins, 1
    set pindirs, 1
    cfg coder_tx mode=nrz idle en invert=0
.wrap_target
    pull block
    mov x, osr
raw:
    pull block
    out line, 32
    jmp x-- raw
    pull block
    mov y, osr
cw:
    pull block
    crc reset
    crc enable
    out line, 21
    crc disable
    crc emit
    out line, 1
    jmp y-- cw
.wrap
