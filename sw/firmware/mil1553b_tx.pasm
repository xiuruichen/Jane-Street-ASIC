; MIL-STD-1553B transmitter: command or status words and data words with sync, Manchester coding and parity.
;
; Instructions : 33 (of 256)
; Engines/pins : 1 engine. P14 = data to a 1553 transceiver, single-ended: high = positive bus voltage.
;                The pin is low between messages, but an idle bus carries no voltage. The transceiver's
;                transmit enable must therefore be switched outside this program.
; Protocol     : 1 Mbit/s. Word = 3 us sync, 16 bits, most significant first, odd parity bit = 20 us.
;                One = high then low, zero = low then high. Command and status sync = high 1.5 us, low
;                1.5 us. Data sync = the inverse. The words of a message follow each other without a gap.
; Host         : one word per bus word: bit 31 = 1 for a command or status sync, bit 30 = 1 to idle for 4 us
;                first (command words only), bits 29:14 = the 16 bits. The next data word must be queued
;                before the current one ends, or the message is broken.
;                CRC bank B must be loaded with the 1-bit odd parity setting (see the test).
; Timing       : tick = 0.5 us (30 clk). Sync = 3 + 3 ticks, then 34 half-bits from the line coder. The program
;                counts these instead of polling, so the next sync starts exactly 20 us after the last.
;                The 4 us are measured on the pin, from the end of the parity bit to the start of the sync.
;                The standard measures from the middle of that bit to the middle of the sync: 6 us here,
;                against a minimum of 4 us.
; Not included : receiver, response time, bus controller schedule.
; Source       : MIL-STD-1553B (1978), read: 4.3.3.2 to 4.3.3.7 and 4.5.2.1.1.2.
; Oracle       : sw/tests/test_fw_mil1553b.py, a decoder in Python that requires every edge to be exact.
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
    pull block              side 0          ; command<<31 | idle<<30 | data<<14
    out x, 1                side 0          ; command flag
    out y, 1                side 0          ; idle-before flag
    jmp !x dsync            side 0
    jmp !y cnogap           side 0 [27]     ; 28 ticks: the next sync starts 34 ticks after the CFG
                                             ; command after an idle bus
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
dsync:                                       ; data word: always contiguous
    nop                     side 0 [27]     ; 28 ticks, as above
    cfg coder_tx mode=manch_inv side 0      ; coder off; tick 1 of 3 low
    crc reset               side 0
    crc enable              side 0
    out line, 16            side 1
    crc disable             side 1
    crc emit                side 1
    cfg coder_tx mode=manch_inv en side 1   ; first data slot
    jmp top                 side 1
