# Compared with PIO and the TI PRU

The other two chips have more engines and faster clocks, and the PRU is by far the stronger general-purpose processor. Lyrebird needs fewer instructions per bit, and each engine has a program memory of its own.

| | RP2040 / RP2350 PIO | TI PRU (ICSSG, AM64x) | Lyrebird |
|---|---|---|---|
| Engines | 8 / 12 state machines | 2 PRU cores plus 4 auxiliary cores | 2 |
| Program memory | 32 instructions, shared by 4 state machines, so a new program for one must fit beside the others | 12 KB per PRU core | 256 instructions per engine, private: this is what makes a [reload while the other engine runs](lyrebird.md#1-change-one-protocol-while-another-runs) possible |
| Manchester, NRZI, bit stuffing | in program code | in program code; Manchester decoding exists for sigma-delta inputs only | programmable hardware, both directions |
| CRC | none in PIO; the DMA engine offers CRC-32 and CRC-16-CCITT | hardware for three fixed polynomials | hardware, any polynomial |
| Clock recovery | in program code (`WAIT` on an edge) | in program code, or fixed-function capture units | divider re-centres on edges |
| Timing contract | 1 cycle plus delay | general-purpose core | 1 tick plus delay, proven on the RTL |
| General computing | minimal | full 32-bit processor with multiplier | minimal: add, subtract, and, or, xor |

Sources: RP2350 datasheet, chapter 11 and section 12.6; TI SPRUIM2, sections 6.4.1.1 and 6.4.6.2.2.
