; IRIG-B DC level-shift time code transmitter, format B (1 pps, 100 index counts per frame).
;
; Instructions : 134 (of 256)
; Engines/pins : 1 engine. Output on P14 (SET group, 1 pin). Idle low.
; Protocol     : IRIG Standard 200-04, format B. Index count = 10 ms. Binary 0 = high 2 ms,
;                low 8 ms; binary 1 = high 5 ms, low 5 ms; position identifier and reference
;                bit = high 8 ms, low 2 ms (sections 3.2.3 to 3.2.5, 3.2.8).
;                Markers: Pr (reference, index 0), P1..P9 (indices 9,19,...,89) and P0
;                (index 99, one index count before Pr, section 3.2.4 and 3.2.5). Data bits fill
;                the other 89 indices: 1-8, 10-18, ..., 80-88, 90-98.
; Host         : pushes only the 89 data bits of each frame, in index order, MSB first, 32 per
;                word (the last word is left-aligned). The program creates every width and
;                every marker.
; Timing       : tick = 0.25 ms (baud=4000, divider 15000 at 60 MHz). Index count = 40 ticks.
;                Frame = 4000 ticks = 1 s. Each index starts with its high pulse. The bit for
;                the next index is read (out, jmp !x) in the last 2 ticks of the current index's
;                low part, so the high edge lands on the index boundary.
; Oracle       : test_fw_irigb.py, an independent decoder. It reads only the pin waveform and
;                literal tables from IRIG 200-04: Table 3-3 BCD digit positions,
;                section 3.2.6 SBS (indices 80-88 = 2^0..2^8, P9 at 89,
;                90-97 = 2^9..2^16). Year (Table 6-6) and control function bits are NOT covered:
;                the year tens weights are garbled in the extracted text; the host sends zeros.
;                Source text read: IRIG 200-04 extracted with pypdf (sections 3.2.x and tables).
.define PIN 14
.define FCLK 60000000

.config {
    set_base=PIN set_count=1
    autopull=1 pull_thresh=32 out_shift_right=0
    baud=4000 fclk=FCLK
}
    set pindirs, 1
M0:                                ; marker Pr: 8 ms high (32 ticks), 2 ms low (8 ticks)
    set pins, 1 [30]                ; 31 ticks high
    set y, 7                         ; 1 tick high; y = 8-1 so the check falls through after 8 symbols
    set pins, 0 [5]                 ; 6 ticks low
T0:
    out x, 1                        ; read the bit for the next index (last 2 low ticks)
    jmp !x Z0
    set pins, 1 [19]                ; O0: binary 1, 20 ticks high (5 ms)
    set pins, 0 [15]                ; 16 ticks low
    jmp C0
Z0:
    set pins, 1 [7]                 ; binary 0, 8 ticks high (2 ms)
    set pins, 0 [27]                ; 28 ticks low
    jmp C0
C0:
    jmp y-- T0                     ; 1 tick low; taken = next data symbol, else fall to dummy
    set pins, 0 [1]                 ; 2 ticks low (same as the T ops on the taken path), then next marker
M1:                                ; marker P1: 8 ms high (32 ticks), 2 ms low (8 ticks)
    set pins, 1 [30]                ; 31 ticks high
    set y, 8                         ; 1 tick high; y = 9-1 so the check falls through after 9 symbols
    set pins, 0 [5]                 ; 6 ticks low
T1:
    out x, 1                        ; read the bit for the next index (last 2 low ticks)
    jmp !x Z1
    set pins, 1 [19]                ; O1: binary 1, 20 ticks high (5 ms)
    set pins, 0 [15]                ; 16 ticks low
    jmp C1
Z1:
    set pins, 1 [7]                 ; binary 0, 8 ticks high (2 ms)
    set pins, 0 [27]                ; 28 ticks low
    jmp C1
C1:
    jmp y-- T1                     ; 1 tick low; taken = next data symbol, else fall to dummy
    set pins, 0 [1]                 ; 2 ticks low (same as the T ops on the taken path), then next marker
M2:                                ; marker P2: 8 ms high (32 ticks), 2 ms low (8 ticks)
    set pins, 1 [30]                ; 31 ticks high
    set y, 8                         ; 1 tick high; y = 9-1 so the check falls through after 9 symbols
    set pins, 0 [5]                 ; 6 ticks low
T2:
    out x, 1                        ; read the bit for the next index (last 2 low ticks)
    jmp !x Z2
    set pins, 1 [19]                ; O2: binary 1, 20 ticks high (5 ms)
    set pins, 0 [15]                ; 16 ticks low
    jmp C2
Z2:
    set pins, 1 [7]                 ; binary 0, 8 ticks high (2 ms)
    set pins, 0 [27]                ; 28 ticks low
    jmp C2
C2:
    jmp y-- T2                     ; 1 tick low; taken = next data symbol, else fall to dummy
    set pins, 0 [1]                 ; 2 ticks low (same as the T ops on the taken path), then next marker
M3:                                ; marker P3: 8 ms high (32 ticks), 2 ms low (8 ticks)
    set pins, 1 [30]                ; 31 ticks high
    set y, 8                         ; 1 tick high; y = 9-1 so the check falls through after 9 symbols
    set pins, 0 [5]                 ; 6 ticks low
T3:
    out x, 1                        ; read the bit for the next index (last 2 low ticks)
    jmp !x Z3
    set pins, 1 [19]                ; O3: binary 1, 20 ticks high (5 ms)
    set pins, 0 [15]                ; 16 ticks low
    jmp C3
Z3:
    set pins, 1 [7]                 ; binary 0, 8 ticks high (2 ms)
    set pins, 0 [27]                ; 28 ticks low
    jmp C3
C3:
    jmp y-- T3                     ; 1 tick low; taken = next data symbol, else fall to dummy
    set pins, 0 [1]                 ; 2 ticks low (same as the T ops on the taken path), then next marker
M4:                                ; marker P4: 8 ms high (32 ticks), 2 ms low (8 ticks)
    set pins, 1 [30]                ; 31 ticks high
    set y, 8                         ; 1 tick high; y = 9-1 so the check falls through after 9 symbols
    set pins, 0 [5]                 ; 6 ticks low
T4:
    out x, 1                        ; read the bit for the next index (last 2 low ticks)
    jmp !x Z4
    set pins, 1 [19]                ; O4: binary 1, 20 ticks high (5 ms)
    set pins, 0 [15]                ; 16 ticks low
    jmp C4
Z4:
    set pins, 1 [7]                 ; binary 0, 8 ticks high (2 ms)
    set pins, 0 [27]                ; 28 ticks low
    jmp C4
C4:
    jmp y-- T4                     ; 1 tick low; taken = next data symbol, else fall to dummy
    set pins, 0 [1]                 ; 2 ticks low (same as the T ops on the taken path), then next marker
M5:                                ; marker P5: 8 ms high (32 ticks), 2 ms low (8 ticks)
    set pins, 1 [30]                ; 31 ticks high
    set y, 8                         ; 1 tick high; y = 9-1 so the check falls through after 9 symbols
    set pins, 0 [5]                 ; 6 ticks low
T5:
    out x, 1                        ; read the bit for the next index (last 2 low ticks)
    jmp !x Z5
    set pins, 1 [19]                ; O5: binary 1, 20 ticks high (5 ms)
    set pins, 0 [15]                ; 16 ticks low
    jmp C5
Z5:
    set pins, 1 [7]                 ; binary 0, 8 ticks high (2 ms)
    set pins, 0 [27]                ; 28 ticks low
    jmp C5
C5:
    jmp y-- T5                     ; 1 tick low; taken = next data symbol, else fall to dummy
    set pins, 0 [1]                 ; 2 ticks low (same as the T ops on the taken path), then next marker
M6:                                ; marker P6: 8 ms high (32 ticks), 2 ms low (8 ticks)
    set pins, 1 [30]                ; 31 ticks high
    set y, 8                         ; 1 tick high; y = 9-1 so the check falls through after 9 symbols
    set pins, 0 [5]                 ; 6 ticks low
T6:
    out x, 1                        ; read the bit for the next index (last 2 low ticks)
    jmp !x Z6
    set pins, 1 [19]                ; O6: binary 1, 20 ticks high (5 ms)
    set pins, 0 [15]                ; 16 ticks low
    jmp C6
Z6:
    set pins, 1 [7]                 ; binary 0, 8 ticks high (2 ms)
    set pins, 0 [27]                ; 28 ticks low
    jmp C6
C6:
    jmp y-- T6                     ; 1 tick low; taken = next data symbol, else fall to dummy
    set pins, 0 [1]                 ; 2 ticks low (same as the T ops on the taken path), then next marker
M7:                                ; marker P7: 8 ms high (32 ticks), 2 ms low (8 ticks)
    set pins, 1 [30]                ; 31 ticks high
    set y, 8                         ; 1 tick high; y = 9-1 so the check falls through after 9 symbols
    set pins, 0 [5]                 ; 6 ticks low
T7:
    out x, 1                        ; read the bit for the next index (last 2 low ticks)
    jmp !x Z7
    set pins, 1 [19]                ; O7: binary 1, 20 ticks high (5 ms)
    set pins, 0 [15]                ; 16 ticks low
    jmp C7
Z7:
    set pins, 1 [7]                 ; binary 0, 8 ticks high (2 ms)
    set pins, 0 [27]                ; 28 ticks low
    jmp C7
C7:
    jmp y-- T7                     ; 1 tick low; taken = next data symbol, else fall to dummy
    set pins, 0 [1]                 ; 2 ticks low (same as the T ops on the taken path), then next marker
M8:                                ; marker P8: 8 ms high (32 ticks), 2 ms low (8 ticks)
    set pins, 1 [30]                ; 31 ticks high
    set y, 8                         ; 1 tick high; y = 9-1 so the check falls through after 9 symbols
    set pins, 0 [5]                 ; 6 ticks low
T8:
    out x, 1                        ; read the bit for the next index (last 2 low ticks)
    jmp !x Z8
    set pins, 1 [19]                ; O8: binary 1, 20 ticks high (5 ms)
    set pins, 0 [15]                ; 16 ticks low
    jmp C8
Z8:
    set pins, 1 [7]                 ; binary 0, 8 ticks high (2 ms)
    set pins, 0 [27]                ; 28 ticks low
    jmp C8
C8:
    jmp y-- T8                     ; 1 tick low; taken = next data symbol, else fall to dummy
    set pins, 0 [1]                 ; 2 ticks low (same as the T ops on the taken path), then next marker
M9:                                ; marker P9: 8 ms high (32 ticks), 2 ms low (8 ticks)
    set pins, 1 [30]                ; 31 ticks high
    set y, 8                         ; 1 tick high; y = 9-1 so the check falls through after 9 symbols
    set pins, 0 [5]                 ; 6 ticks low
T9:
    out x, 1                        ; read the bit for the next index (last 2 low ticks)
    jmp !x Z9
    set pins, 1 [19]                ; O9: binary 1, 20 ticks high (5 ms)
    set pins, 0 [15]                ; 16 ticks low
    jmp C9
Z9:
    set pins, 1 [7]                 ; binary 0, 8 ticks high (2 ms)
    set pins, 0 [27]                ; 28 ticks low
    jmp C9
C9:
    jmp y-- T9                     ; 1 tick low; taken = next data symbol, else fall to dummy
    set pins, 0 [1]                 ; 2 ticks low (same as the T ops on the taken path), then next marker
M10:                                ; P0 (index 99): 8 ms high (32 ticks), 2 ms low (8 ticks)
    set pins, 1 [31]                ; 32 ticks high
    set pins, 0 [6]                 ; 7 ticks low
    jmp M0                          ; 1 tick low, then Pr
