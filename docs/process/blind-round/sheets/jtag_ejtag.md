# Protocol sheet: MIPS EJTAG test access port, probe side

## Spec
MIPS EJTAG Specification, document MD00047, Revision 6.10: TAP instructions and registers sections 4.2 to 4.5, processor accesses section 4.6.4, timing Table 11.6. The TAP controller is that of IEEE 1149.1.

## Chip role
The chip is the EJTAG probe. The bench models one 32-bit MIPS processor that has just been reset. In Debug Mode the processor fetches, loads and stores in the memory segment that the probe serves (dmseg, from FF200000h). The probe has to answer each of these accesses.

## Pins (chip side)
- P0: TCK, output, idle low.
- P1: TMS, output.
- P2: TDI, output, data to the target.
- P3: TDO, input, data from the target. The chip must never drive it. It is high outside Shift-DR and Shift-IR (pull-up).

There are no TRST* and RST* pins. Drive P0, P1 and P2 from setup() on. During setup, bring the TAP controller to Test-Logic-Reset with at least five TCK rising edges while TMS is high, then to Run-Test/Idle. When setup() returns, TCK is low and the controller is in Run-Test/Idle.

## Polarity and bit order
- The target takes TMS and TDI on the rising edge of TCK. It changes TDO after the falling edge of TCK. Take TDO while TCK is high, or just before TCK rises.
- Least significant bit first in every scan.
- IR scans have 5 bits. All DR scans here have 32 bits.

| Instruction | Code | Data register |
|---|---|---|
| IDCODE | 01h | device identification, read only |
| IMPCODE | 03h | implementation, read only |
| ADDRESS | 08h | address of the pending processor access, read only here |
| DATA | 09h | data of the processor access |
| CONTROL | 0Ah | EJTAG control register |

Bits of CONTROL used here: Rocc 31, PRnW 19 (1: the processor stores, 0: it loads or fetches), PrAcc 18 (1: an access is pending; writing 0 finishes it, writing 1 changes nothing), ProbEn 15, ProbTrap 14, EjtagBrk 12, DM 3. Bits without a defined value may be read as 0 or 1.

TDI may have any level in scans of IDCODE, IMPCODE and ADDRESS, and in the DATA scan of a store.

## Scans
- An IR scan is needed only when the instruction changes. An IR scan that selects the same instruction again is allowed. Select no other instruction than the five above.
- From Update-IR and Update-DR, go on to the next scan through Run-Test/Idle or directly through Select-DR-Scan. Any number of TCK cycles in Run-Test/Idle is allowed.
- After setup, do not use Pause-IR, Pause-DR or Test-Logic-Reset.

## Rate
Any TCK rate within the limits below (at most 30 MHz with whole clocks).

## Timing (Table 11.6, measured at the pins; 1 clock is 16.67 ns at 60 MHz)
- TCK cycle: at least 25 ns (2 clocks). TCK high and TCK low: at least 10 ns (1 clock) each.
- TMS and TDI set-up before TCK rises: at least 5 ns (1 clock). Hold after TCK rises: at least 3 ns (1 clock). They must not change in the same clock as a rising edge.
- TDO is valid 5 ns (1 clock) after the falling edge of TCK.

## Transactions
`transact` takes one dict per transaction. Values are 32-bit ints.
- `{"op": "idcode"}`: one DR scan of IDCODE.
- `{"op": "impcode"}`: one DR scan of IMPCODE.
- `{"op": "control", "value": V}`: one DR scan of CONTROL that writes V.
- `{"op": "serve", "data": D}`: serve one processor access, with these DR scans in this order:
  1. CONTROL, writing 8004C000h. Repeat this scan until PrAcc is 1 in the value read. No more than a few repeats are needed.
  2. ADDRESS.
  3. DATA. If PRnW was 0, write D, which is the value that the processor loads or fetches. If PRnW was 1, read the value that the processor stores.
  4. CONTROL, writing 8000C000h, which finishes the access.

No other DR scans are allowed.

The test sends twelve, in this order: idcode; impcode; control with 0004C000h (acknowledges the reset, Rocc written 0); control with 8004D000h (debug interrupt); seven times serve; control with 8004C000h. The order of loads and stores, the addresses and the data are chosen at random.

## transact and waits
- `idcode`, `impcode` and `control` return the 32-bit value read in their DR scan, as an int.
- `serve` returns a list: `[0, address]` for a load or fetch, `[1, address, data]` for a store.

## Allowed gaps
TCK may stay low or high for any time, in any state.

## Run
The bench runs for at most 6000000 clocks (100 ms). The run ends 2000 clocks after the last transact returns. At the end TCK must be low and the TAP controller in Run-Test/Idle.
