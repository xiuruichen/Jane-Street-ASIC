; S/PDIF (IEC 60958) transmitter: biphase-mark coding with firmware-built preambles.
;
; Instructions : 43 (of 256)
; Engines/pins : 2 engines. Engine 0 (this program) has no pins: it expands each host word to the
;                64 half-cells of one subframe and pushes them to engine 1 (the host sets rx_dest = 1
;                on engine 0). Engine 1 runs spdif_line.pasm and drives the line on P0.
; Protocol     : a subframe is 32 cells: 4 preamble cells (8 half-cells that violate biphase-mark),
;                24 sample bits LSB first (the 4 auxiliary bits are the 4 LSBs), V, U, C, P. Every cell
;                starts with a transition; a 1 has a second transition in the middle of the cell.
;                P makes bits 4..31 carry an even number of ones. A frame is two subframes; a block
;                is 192 frames (preamble B on the first left subframe, M on other left subframes,
;                W on right subframes).
; Host         : one TX word per subframe: bits [1:0] preamble (0 = M, 1 = B, 2 = W), [25:2] the
;                24-bit sample, [26] V, [27] U, [28] C. The host owns the frame and block counters
;                and the 192-bit channel status stream; the engine owns the biphase-mark coding, the
;                preambles and the parity bit.
; Timing       : engine 1 outputs one half-cell per tick (div = 9 + 196/256 = 9.765625 clks), so a
;                frame is 128 ticks = 1250 clks = exactly 48.000 kHz at 60 MHz (3.072 MHz cell rate).
;                This engine runs at the minimum divider: one subframe takes 7 instructions per bit
;                (about 200 instructions, 400 clks at the 2-clk fetch) against 625 clks of line time.
; Oracle       : an independent decoder written from IEC 60958-1 that works on edge timestamps only
;                (test_fw_spdif.py), and sigrok-cli spdif.
; Spec         : IEC 60958-1 and -3 (digital audio interface, consumer format).
;
; State: the line level at the end of the preamble and of every subframe is 0 (parity guarantees it),
; so the code runs in two copies. a_bit: the line is low before this cell. b_bit: the line is high.
; y holds 1 (the source of a half-cell 1).
.define DIV 1
.config {
    div=DIV                         ; build with DIV=2 for divider minimum 2
    out_shift_right=1 in_shift_right=0
    push_thresh=32 pull_thresh=29
}
    set y, 1
sub:
    pull block
    out x, 2                        ; preamble code
    jmp !x pre_m
    jmp x!=y pre_w
pre_b:
    set x, 0xE8                     ; 1110 1000
    in x, 8
    jmp a_bit
pre_m:
    set x, 0xE2                     ; 1110 0010
    in x, 8
    jmp a_bit
pre_w:
    set x, 0xE4                     ; 1110 0100
    in x, 8
    jmp a_bit
a_bit:                              ; line low: the cell starts high
    out x, 1
    in y, 1
    jmp !x a_d0
    in null, 1                      ; a 1 toggles again: low, state stays
    push iffull block
    jmp osre par_a
    jmp a_bit
a_d0:
    in y, 1                         ; a 0 stays high: state becomes high
    push iffull block
    jmp osre par_b
    jmp b_bit
b_bit:                              ; line high: the cell starts low
    out x, 1
    in null, 1
    jmp !x b_d0
    in y, 1                         ; a 1 toggles again: high, state stays
    push iffull block
    jmp osre par_b
    jmp b_bit
b_d0:
    in null, 1                      ; a 0 stays low: state becomes low
    push iffull block
    jmp osre par_a
    jmp a_bit
par_a:                              ; P = 1 keeps the line low
    in y, 1
    in null, 1
    push iffull block
    jmp sub
par_b:                              ; P = 0 brings the line low
    in null, 2
    push iffull block
    jmp sub
