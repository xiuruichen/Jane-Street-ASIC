# sda2506 judge notes (judge-only)

## Sources
- Siemens SDA 2506-5 datasheet, 1-Kbit E2PROM, 06.94, text layer extracted with pymupdf from a third-party copy (zagroselec.ir PDF, saved as ~/blind-refs/specs/sda2506_zagro.pdf, text in sda2506_zagro.txt). Pages 16-22 of the Siemens document: Circuit Description, Reprogram, Reset, Total Erase, Pin definitions, Absolute maximum ratings, Characteristics (CLK timing, tER and tWR 10-20 ms, tGL 20 ms, tCE 5 us, delta-t CE to D 2.5 us, tHD and tDD 2.5 us).
- Manufacturer's original PDF and other copies were not reachable (WebFetch 403 on one site, binary-only on another). Figures 1-3 (read, reprogram, erase and write timing diagrams) are not in the text layer; the judge follows the prose.

## Choices
- Pins: P0 CE, P1 CLK (phi), P2 D. D is open drain: the device side drives low or releases, the wire is the AND of chip drive and device drive, high when nobody drives low.
- Entry: bits sampled on CLK falling edges while CE high (datasheet: D hold around falling edge, data delay after falling edge).
- Readout: bit k appears after falling edge k+1 (the datasheet says the first pulse after CE low transfers the word and "with the trailing edge of the first clock pulse" D0 is readable). Judge needs at least 8 pulses (the first pulse brings out D0, each further pulse shifts one bit, so 8 pulses give D0 to D7). Earlier draft required 9; reduced to 8 in this review (datasheet text does not require a 9th pulse). Sheet states "at least 8".
- Reprogram: CB = 1 at the last position of the entry word; D level at CE fall selects erase (1) or write (0). Erase+write uses two CE cycles: erase (16-bit word, D=1), then write with no new bits (D=0), as the datasheet's fig. 3 text describes.
- Start pulse: one CLK pulse, 5 us or more after CE fall, D held until its falling edge. Programming time is measured from that falling edge to CE rise; accepted range 10-20 ms.
- Timing rules applied both ways: no CLK edge within 5 us of any CE edge, no chip D edge within 2.5 us of any CE edge, no chip D edge within 2.5 us of a CLK falling edge. The datasheet gives tCE and delta-t without direction; applying both directions is stricter than the minimum reading.
- Device model: contents INIT = 0xA5 before the first erase. Erase sets FF. Write ANDs the stored byte with the data (after an erase this gives the data).
- Selftest device programming time 10.2 ms (612000 clocks), the minimum, to keep the selftest short. The real run uses whatever the chip picks in 10-20 ms.

- Open drain vs entry: a released D is indistinguishable from a 1 on the wire. The sheet therefore requires the chip to drive D actively to both levels during control word entry and reprogramming. The judge fails when the chip's D is not driven there ("DATA not driven ... control word entry"). Readout keeps D released.
- CE and CLK: judge requires both driven by the chip from setup to end (drv_ce, drv_ck nets). Undriven CE or CLK is rejected (selftest cases).

## sigrok readback (rule A)
- Decoder: pd_sda2506.py (Max Weller, 2018, 143 lines), read in full. Channels clk, d, ce. Annotation class "data" carries readout bytes as two hex digits; other data-class texts contain a colon ("addr: 0A", "Erase: 0A", "Write to ...").
- Judge: after raw checks, write_vcd(names ck, dwire, ce; real=True), sigrok DECODER "sda2506:clk=ck:d=dwire:ce=ce", annotation "sda2506=data", downsample 5. Keeps annotation texts matching ^[0-9A-F]{2}$ and compares the list, in order, with the expected read values ("%02X"). Compares the bus value dwire, not the chip-side value.
- Why this is enough: the decoder reads readout bits at a falling edge plus 2.5 us, and the readback needs those bits right. Start pulses during programming do not reach the data path (the decoder waits for CE rise in write/erase branches). Stale command bits from erase are not compared.
- Selftest: legal cases pass the readback (the 2 accepted cases compare 1 read each), so the decoder returns the expected bytes on legal waveforms.
- Decoder-only case: none constructed. Every read value is already checked on the wire by the raw check (dwire sampled at the rising edge after each falling edge) before the readback runs.

## Decoder vs datasheet (recorded, decision in judge)
1. Command entry: decoder samples command bits on CLK rising edges while CE is high (pd line 94-98). Datasheet (tHD 2.5 us before/after the falling edge) and the judge sample on falling edges. Our waveform keeps D stable across both edges, so the readback is unaffected; the judge follows the datasheet.
2. Data-ready wait: pd line 105 comment says "Wait 25 us"; the code computes int(2.5 * (1e6 / samplerate)), which is 2.5 us. Code matches tDD (2.5 us); comment is wrong.
3. Erase then write without new entry: decoder does not reset its command bits at CE fall, so the second (no-bit) CE cycle re-decodes stale bits and prints stale "Write to" text. Readback ignores all annotations with a colon, so this does not affect the check.
4. Read D0 order: decoder assembles readout bits LSB first (putdata), matching the datasheet "D0 first as LSB".

## Limit traceability (every judge.py limit)
- CLK high HI_MIN 150 / HI_MAX 3600 clocks (2.5 to 60 us): datasheet characteristics table, "Clock Pulse Phi, High duration tH" (sda2506_zagro.txt lines 249-254).
- CLK low LO_MIN 300 clocks (5 us): same table, "Low duration tL" (lines 255-258).
- CE edge to CLK edge T_CE 300 clocks (5 us): "Time between rising and falling edge CE to Phi, tCE" (lines 264-268).
- D edge to CE edge and to CLK falling edge T_DATA 150 clocks (2.5 us): "CE to D delta-t" (lines 259-263) and data hold/delay tHD, tDD (lines 269-278). Applied in both directions (choice, see Choices).
- Programming time 10-20 ms: tER, tWR (lines 287-296). Tolerance is the judge's accepted range.
- MAX_CLKS 4000000 and TAIL 10000 clocks: choice of this round (run length; quiet time after the last transaction).
- INIT 0xA5: device model only, not a limit on the chip.
- tR and tF (1 us) are not checked.

## Extremes (exp_ext_sda.py, full check() on fake chip, rc 0)
- Accepted: write+read at CLK high 2.5 us, low 5 us, CE-CLK 5 us, DATA 2.5 us, program 10 ms (min); erase+read program 20 ms (max); CLK high 60 us (max).
- Rejected one clock outside: program 10 ms minus 1 clock, 20 ms plus 1 clock; CLK high 2.5 us minus 1 clock, 60 us plus 1 clock; CLK low 5 us minus 1 clock.

## Selftest cases (current, 11 total, rc 0)
- spec write+read, slower CLK, erase+read, payload flip (erase address bit 0), write data bit 0 flip, missing txn, wrong return, start pulse 100 clocks after CE fall, programming 5 ms, DATA undriven during entry, CLK undriven, CE undriven.

## Risks and doubts
- The text layer lacks the timing diagrams. Exact tHD and tDD references (around falling edge vs rising edge) follow the prose: data stable 2.5 us before and after the falling edge.
- The datasheet's "time between rising and falling edge CE to D" (delta-t, 2.5 us) is ambiguous in direction. The judge enforces both directions.
- Total erase (TP2 = 5 V) mode is not tested. Write without erase (D=0 on a 16-bit word, no prior erase) is not tested.
- Only one start pulse per programming is checked; a chip sending extra pulses during programming fails.
- Run cost: programming is chip-chosen at 10-20 ms per phase. Worst case about 3.7M clocks for the 4 transactions (write = two phases of 20 ms, erase = one phase of 20 ms). MAX_CLKS = 4M. Selftest takes about 1 min per case (about 0.65M clocks each, write case 1.25M).
- Selftest uses a scripted chip, not the author's; sanity only.

## Chip feasibility (60 MHz)
- CLK period 8.7 us (520 clocks): high 200 clocks (3.3 us), low 320 clocks (5.3 us). Both inside the datasheet limits.
- Programming 10-20 ms needs a counter of about 20 bits (1.2M). Feasible with a 256-instruction engine that loops on a counter.
- Inputs have a 2-flop synchronizer (2-3 clocks) which is far below the 2.5 us D-edge margins. Feasible.
- Bit entry and readout need roughly 20-30 instructions per bit. Feasible.

## Third read
- Added so that the decoder reads back three different bytes: the written value, FF after the erase, and a preset byte at a random third address. Preset contents are (address * 167 + 29) mod 256, a choice of this round; the sheet says only that they are preset.
