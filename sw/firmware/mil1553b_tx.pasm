; MIL-STD-1553B bus transmitter: command or data word, sync, Manchester, odd parity.
;
; Instructions : 22 (of 256)
; Engines/pins : 1 engine. Bus output = PIN (default P14), single-ended, idle low,
;                driven by the TX line coder in MANCHESTER_INV mode (SET drives the sync).
; Protocol     : 1 us bit, 0.5 us half-bit. Word = 3 us sync (command: high 1.5 us then
;                low 1.5 us; data: low then high) + 16 data bits MSB first + 1 odd
;                parity bit over the 16 data bits, 20 us in all. Logic 1 is high then
;                low, logic 0 is low then high. Minimum 4 us between words.
; Host         : two TX words per frame. First: control word (1 = command sync,
;                0 = data sync). Second: data word, 16 data bits in bits 31:16 (MSB
;                first on the wire, bits 15:0 unused).
; CRC          : bank B = host-loaded odd parity (x + 1, init 1); the 16 data bits go
;                through the CRC tap and CRC EMIT queues the parity bit on the line.
; Timing       : tick = 0.5 us (div = fclk / 2e6 = 30 clks). The first coder slot is
;                the tick of the CFG that enables it, so each sync is exactly 3 + 3
;                ticks before that CFG. Each bit 2 ticks; gap 8 ticks.
; Oracle       : Python decoder written from MIL-STD-1553B (test_fw_mil1553b.py).
;                Spec: MIL-STD-1553B sections 4.3.2 (Manchester), 4.3.3 (sync), odd parity.
.define PIN 14
.define FCLK 60000000

.config {
    out_base=PIN out_count=1
    set_base=PIN set_count=1
    out_shift_right=0
    baud=2000000 fclk=FCLK
}
    set pindirs, 1
    set pins, 0
.wrap_target
    pull block                      ; control word: 1 = command sync, 0 = data sync
    mov x, osr
    pull block                      ; data word, bits 31:16
    cfg crc_ctl bank=b              ; odd parity bank, host-loaded
    crc reset
    crc enable
    out line, 16                    ; 16 data bits into the line buffer, MSB first (CRC tap)
    crc disable
    crc emit                        ; odd parity bit queued behind the data
    jmp !x data_sync
    set pins, 1 [2]                 ; command sync: 3 ticks high, then 3 ticks low
    set pins, 0 [2]
    cfg coder_tx mode=manch_inv en  ; this tick is the first data slot
    jmp done
data_sync:
    set pins, 0 [2]                 ; data sync: 3 ticks low, then 3 ticks high
    set pins, 1 [2]
    cfg coder_tx mode=manch_inv en  ; this tick is the first data slot
done:
busy:
    jmp !ltx_empty busy             ; wait until the last Manchester half-bit is out
    cfg coder_tx mode=manch_inv     ; coder off; the gap is idle low
    set pins, 0 [7]                 ; 8 ticks = 4 us idle gap before the next sync
.wrap
