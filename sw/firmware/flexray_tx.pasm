; FlexRay transmit: one frame per host block, 10 Mbit/s, channel A framing.
;
; Instructions : 40 (of 256)
; Engines/pins : 1 engine. TX = PIN (default P14) from the TX line coder (NRZ, idle high,
;                no stuffing). The CRC unit is bank A (frame CRC-24), host-loaded.
; Protocol     : TSS (6 dominant bits), FSS (1 recessive bit), then one BSS (1,0) before
;                every byte of header, payload and frame CRC, then FES (0,1) and the channel
;                idle delimiter (11 recessive bits). Bytes are sent MSB first. The frame CRC
;                covers header and payload bits (not FSS, BSS or the CRC itself) and is
;                computed on the chip. The header CRC (CRC-11 over sync, startup, ID and
;                length) is computed by the host and sent as header bytes.
; Host         : word 0 = number of bytes after it (5 header bytes + payload bytes). Then one
;                word per byte, the byte in bits 31:24 (the rest is ignored). The five header
;                bytes are the 40 header bits after FSS (reserved, PPI, NF, sync, startup,
;                frame ID, payload length in 16-bit words, header CRC, cycle count).
; CRC          : bank A must be loaded by the host as CRC-24/FLEXRAY-A (width 24, poly 0x5D6DCB,
;                init 0xFEDCBA, no reflection, xorout 0). The default CRC1_PARITY is a placeholder;
;                the test overrides it with crc_a=. The CRC is read with IN CRC (not EMIT), so
;                each CRC byte can get its own BSS.
; Timing       : one tick per bit: baud = 10 Mbit/s at fclk 60 MHz, so 6 clk per bit.
; Oracle       : crccheck Crc24FlexrayA for the frame CRC, an exact bit-level expected wire
;                sequence in the test, and the sigrok flexray decoder (header CRC, frame CRC,
;                IDs, lengths, cycle codes, payload bytes).
; Source       : the frame layout, BSS "10" and CRC constants are as read from the sigrok
;                flexray decoder (pd.py), not checked against the FlexRay spec text. TSS of
;                6 dominant bits is a choice within the 3..15 range, also unchecked.
; Scope        : frame encoder only: no slot scheduling, no clock sync, no dynamic segment.
.define PIN 14
.define BAUD 10000000
.define FCLK 60000000

.config {
    out_base=PIN out_count=1
    set_base=PIN set_count=1
    baud=BAUD fclk=FCLK
    out_shift_right=0
    in_shift_right=0
    crc_a=CRC1_PARITY
}
    set pins, 1
    set pindirs, 1
    cfg coder_tx mode=nrz idle en stuff=0
.wrap_target
    pull block                      ; byte count (header + payload)
    mov y, osr
    sub y, 1
    mov isr, null                   ; X = BSS pattern 0b10 (1 then 0) in the top two bits
    set x, 2
    in x, 2
    in null, 30
    mov x, isr
    crc reset
    mov osr, null
    out line, 6                     ; TSS: six dominant bits (lead time for the first byte)
    mov osr, ~null
    out line, 1                     ; FSS
byte:
    crc disable                     ; BSS stays out of the CRC; waits for the last byte
    mov osr, x
    out line, 2                     ; BSS: 1 then 0
    pull block                      ; next byte, MSB in bit 31
    crc enable
    out line, 8
    jmp y-- byte
    crc disable                     ; wait until every data bit is absorbed
    in crc, 32                      ; frame CRC value, zero-extended
    in null, 8                      ; shift it up so its MSB is bit 31
    mov x, isr
    set y, 2
cbyte:
    mov osr, ~null
    out line, 1                     ; BSS before each CRC byte: 1 then 0
    mov osr, null
    out line, 1
    mov osr, x                      ; restore the CRC bytes not yet sent
    out line, 8
    mov x, osr
    jmp y-- cbyte
    mov osr, null
    out line, 1                     ; FES: 0 then 1 ...
    mov osr, ~null
    out line, 12                    ; ... then 1 and the 11 recessive bits of the idle delimiter
.wrap
