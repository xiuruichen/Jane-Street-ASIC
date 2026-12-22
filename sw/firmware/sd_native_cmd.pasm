; SD card native-mode (1-bit SD bus) command engine: power-up clocks, 48-bit command frames on CMD,
; response capture for R1/R3/R6/R7 (48 bits) and R2 (136 bits), 8 trailing clocks.
;
; Instructions : 60 (of 256)
; Engines/pins : 1 engine. CLK = P0 (side-set). CMD = P1, one bidirectional pin: OUT PINS and
;                SET PINDIRS drive it, IN PINS reads it back (in_base = set_base = out_base = 1).
; Protocol     : SD Physical Layer, native 1-bit bus. Command: start bit 0, transmission bit 1,
;                6-bit index, 32-bit argument, CRC7 << 1 | 1 (end bit). The host changes CMD on the
;                falling CLK edge; the card samples on the rising edge. The host releases CMD
;                (input) while it waits for a response. The response starts after NCR and is read
;                on rising edges. The host then sends 8 clocks with CMD released (trailer).
;                Power-up: CMD held high for 80 clocks (spec minimum 74).
; Clock        : init 400 kHz (tick 15 clks, 10 ticks per clock, 150 clks per period). Word 0 with
;                bit 6 clear sets the fast clock (tick 3 clks, 30 clks per period = 2 MHz).
; CRC7         : host supplied, not computed here (as sd_spi_init.pasm). The test computes it with an
;                independent reference.
; Host         : TX words per command, four words:
;                  w0 = 0x40 | index (bit 6 set; a word with bit 6 clear = switch to the fast clock,
;                       no other words follow)
;                  w1 = 32-bit argument
;                  w2 = CRC7 << 1 | 1 (the byte after the argument, end bit included)
;                  w3 = number of response bits after the start bit: 0 = no response, 47 for R1,
;                       R3, R6 and R7 (48-bit responses), 135 for R2 (136-bit response)
;                RX words per command: none for no response; the response bits after the start bit,
;                packed MSB first: 47 bits = two words (32 bits, then the last 15 bits right
;                aligned); 135 bits = five words (32, 32, 32, 32, 7 bits right aligned). A response
;                that never starts within 64 clocks (NCR) gives one word 0xFFFFFFFF. A real response
;                never gives that word: the card always drives the transmission bit 0 first.
; Timing       : the response poll has a 640-tick timeout (64 clocks at the init clock, or 640 ticks
;                of 3 clks at the fast clock) with the start bit checked on each rising edge.
; Oracle       : sigrok-cli sdcard_sd decoder (command names, arguments, response tokens) on the
;                pin trace; a card model written from the simplified spec that also checks the
;                command CRC7 (independent reference), the init clock count, trailing clocks, clock
;                limit, CMD contention and CMD changes while CLK is high.
; Spec         : SD Physical Layer Simplified Specification v9.00, section 4.7.4 (SD bus
;                protocol: command, response, NCR), 4.7.3 (initialization, 74 clocks), 7.2.1 (CRC7).
.define TICK 15
.define FAST 3
.side_set 1
.config {
    side_base=0
    out_base=1 out_count=1
    set_base=1 set_count=1
    in_base=1
    div=TICK
    autopush=1 push_thresh=32
    out_shift_right=0 in_shift_right=0
}
.macro xfer_tx n                    ; send the top n bits of OSR on CMD; 10 ticks per clock
    set x, \n - 1 side 0
\@b:
    out pins, 1 side 0 [4]
    nop side 1 [3]
    jmp x-- \@b side 1
.endm
    set pindirs, 0 side 0           ; CMD released
    set pins, 1 side 0
    set pindirs, 1 side 0           ; CMD driven high during power-up
    set y, 9 side 0
pwr:
    mov osr, ~null side 0
    xfer_tx 8                       ; 10 x 8 = 80 clocks with CMD high
    jmp y-- pwr side 0
.wrap_target
top:
    pull block side 0               ; w0: 0x40 | index, or 0 = fast clock
    mov y, osr side 0
    and y, 0x40 side 0
    jmp !y fast side 0
    set pindirs, 1 side 0           ; CMD driven
    out null, 24 side 0
    xfer_tx 8                       ; start bit, transmission bit, index
    pull block side 0               ; w1: argument
    xfer_tx 32
    pull block side 0               ; w2: CRC7 << 1 | 1
    out null, 24 side 0
    xfer_tx 8
    pull block side 0               ; w3: response bits after the start bit
    mov y, osr side 0
    set pindirs, 0 side 0           ; CMD released for the response
    jmp !y trailer side 0
    sub y, 1 side 0                 ; y = bits - 1: one body per bit, see rxlow
    setr tmr, 640 side 0            ; NCR timeout, 640 ticks
    set x, 1 side 0
poll:                               ; one clock per pass: sample on the rising edge, test on the next fall
    jmp !x got side 0 [3]           ; start bit (0) seen
    jmp tmr_z none side 0
    mov isr, null side 1
    in pins, 1 side 1 [1]
    mov x, isr side 1
    jmp poll side 1
got:                                ; the start bit's clock is done; this is response bit 1
    mov isr, null side 0
    in pins, 1 side 1 [3]
    jmp y-- rxlow side 1
rxlow:
    nop side 0 [4]
    in pins, 1 side 1 [3]           ; sample on the rising edge
    jmp y-- rxlow side 1
    push block side 0               ; last partial word (bits not yet autopushed)
    jmp trailer side 0
none:
    mov isr, ~null side 0           ; no start bit: marker word
    push block side 0
trailer:
    set y, 7 side 0
trl:
    nop side 0 [4]
    nop side 1 [3]
    jmp y-- trl side 1              ; 8 clocks with CMD released
    jmp top side 0
fast:
    setr div, FAST side 0           ; w0 = 0: switch to the fast clock
.wrap
