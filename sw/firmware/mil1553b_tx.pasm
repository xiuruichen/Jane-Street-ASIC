; MIL-STD-1553B bus transmitter: command word, data words, sync, Manchester, odd parity.
;
; Instructions : 42 (of 256)
; Engines/pins : 1 engine. Bus = PIN (default P14), single-ended, idle low. The TX line coder
;                (MANCHESTER_INV) drives PIN while it is enabled; side-set drives the sync and
;                the idle level (side-set has lower pin priority than the coder).
; Protocol     : 1 us bit, 0.5 us half-bit. Word = 3 us sync + 16 data bits MSB first + 1 odd
;                parity bit = 20 us. Command sync: high 1.5 us then low 1.5 us. Data sync: low
;                1.5 us then high 1.5 us. Logic 1 = high then low; logic 0 = low then high.
;                Words of one message are contiguous (no gap). Each new message starts after
;                an idle of at least 4 us; the host marks the gap on the command word.
; Host         : one 32-bit TX word per bus word: bit 31 = command sync flag, bit 30 = idle
;                4 us before this word, bits 29:14 = 16 data bits (MSB first on the wire).
;                Message = command word, then 1 to 32 data words. Parity is computed by the
;                engine (CRC bank B).
; CRC          : bank B = host-loaded odd parity (x + 1, init 1); the 16 data bits go through
;                the CRC tap and CRC EMIT queues the parity bit behind them.
; Timing       : tick = 0.5 us (baud 2000000 = 30 clk). Sync = 6 ticks (3 + 3). A word is
;                34 coder half-bit slots after its enabling CFG, so the next word's sync starts
;                exactly 34 ticks after that CFG (fixed delay, no drain poll): word period
;                40 ticks = 1200 clk. Idle gap = 8 ticks (4 us) before a sync marked by the host.
; Oracle       : Python decoder written from MIL-STD-1553B (test_fw_mil1553b.py), checking
;                exact sync halves, Manchester bit pairs and the half-bit grid.
;                Spec: MIL-STD-1553B. Contiguous words within a message and a 4 us minimum idle
;                between messages, from the standard's message-format description (as
;                summarised by secondary sources; primary paragraph numbers not verified here).
.define PIN 14
.define FCLK 60000000

.side_set 1
.config {
    out_base=PIN out_count=1
    set_base=PIN set_count=1
    side_base=PIN
    out_shift_right=0
    baud=2000000 fclk=FCLK
}
    set pindirs, 1          side 0
    cfg crc_ctl bank=b      side 0
top:
    pull block              side 0          ; cmd<<31 | gap<<30 | data<<14
    out x, 1                side 0          ; command flag
    out y, 1                side 0          ; idle-before flag
    jmp !x dsync            side 0
    jmp !y cnogap side 0 [27]         ; 28 ticks: the next sync starts 34 ticks after the CFG
cgap:                                        ; command after a message gap
    cfg coder_tx mode=manch_inv side 0 [7]  ; coder off; 8 ticks = 4 us idle low
    crc reset               side 1
    crc enable              side 1
    out line, 16            side 1          ; data bits (CRC tap absorbs them)
    crc disable             side 0
    crc emit                side 0          ; parity behind the data
    nop                     side 0
    cfg coder_tx mode=manch_inv en side 0   ; first data slot
    jmp top                 side 0
cnogap:                                      ; command, contiguous with the previous word
    cfg coder_tx mode=manch_inv side 1      ; coder off; tick 1 of 3 high
    crc reset               side 1
    crc enable              side 1
    out line, 16            side 0
    crc disable             side 0
    crc emit                side 0
    cfg coder_tx mode=manch_inv en side 0   ; first data slot
    jmp top                 side 0
dsync:
    jmp !y dnogap side 0 [27]
dgap:                                        ; data word after a message gap
    cfg coder_tx mode=manch_inv side 0 [7]
    crc reset               side 0
    crc enable              side 0
    out line, 16            side 0
    crc disable             side 1
    crc emit                side 1
    nop                     side 1
    cfg coder_tx mode=manch_inv en side 1
    jmp top                 side 1
dnogap:                                      ; data word, contiguous
    cfg coder_tx mode=manch_inv side 0      ; coder off; tick 1 of 3 low
    crc reset               side 0
    crc enable              side 0
    out line, 16            side 1
    crc disable             side 1
    crc emit                side 1
    cfg coder_tx mode=manch_inv en side 1   ; first data slot
    jmp top                 side 1
