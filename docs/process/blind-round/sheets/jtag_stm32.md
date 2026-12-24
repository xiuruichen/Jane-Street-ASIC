# Protocol sheet: STM32F10xxx JTAG debug port, probe side

## Spec
- ST RM0008 Rev 20, section 31: TAP chain 31.5, ID code 31.6.3, JTAG debug port 31.7 with Table 221. https://www.st.com/resource/en/reference_manual/rm0008-stm32f101xx-stm32f102xx-stm32f103xx-stm32f105xx-and-stm32f107xx-advanced-armbased-32bit-mcus-stmicroelectronics.pdf
- ARM IHI 0031D, chapter B3 (JTAG-DP: scan chains, ACK, WAIT, posted reads). https://developer.arm.com/documentation/ihi0031/d/
- The TAP controller is that of IEEE 1149.1.

## Chip role
The chip is the debug probe. The bench models one STM32F10xxx: two TAPs in series, boundary scan first and Cortex-M3 second, with the debug port, the AHB access port and some memory behind it.

## Pins (chip side)
- P0: TCK, output, idle low.
- P1: TMS, output.
- P2: TDI, output, data to the target.
- P3: TDO, input, data from the target. The chip must never drive it. Its level has no meaning outside Shift-DR and Shift-IR.

There is no NJTRST pin. Drive P0, P1 and P2 from setup() on. During setup, bring both TAP controllers to Test-Logic-Reset with at least five TCK rising edges while TMS is high, then to Run-Test/Idle. When setup() returns, TCK is low and the controllers are in Run-Test/Idle.

## Polarity and bit order
- The target takes TMS and TDI on the rising edge of TCK. It changes TDO after the falling edge of TCK. Take TDO while TCK is high, or just before TCK rises.
- Least significant bit first in every scan.
- TDI goes to the boundary scan TAP, from there to the Cortex-M3 TAP, and from there to TDO.
- IR scan, 9 bits, in the order sent: the 4-bit Cortex-M3 instruction (least significant bit first), then `11111` (BYPASS) for the boundary scan TAP.
- DR scan, in the order sent: the register of the Cortex-M3 TAP, then one more bit of any level for the bypass bit of the boundary scan TAP. The register comes back on TDO in the same bit positions.

| Instruction | Code | Register | DR scan |
|---|---|---|---|
| IDCODE | 1110 | 32 bits, TDI any level | 33 bits |
| DPACC | 1010 | 35 bits | 36 bits |
| APACC | 1011 | 35 bits | 36 bits |

DPACC and APACC, in the order sent (Table 221):
- To the target: RnW (1 read, 0 write), A2, A3, DATA0 to DATA31. DATA may have any level in a read.
- From the target: ACK0, ACK1, ACK2, DATA0 to DATA31. They belong to the access before this one. ACK[2:0] is `010` for OK/FAULT and `001` for WAIT.

## Scans
- Every DR scan comes directly after an IR scan with its instruction, also when the instruction has not changed.
- From Update-IR and Update-DR, go on to the next scan through Run-Test/Idle or directly through Select-DR-Scan. Any number of TCK cycles in Run-Test/Idle is allowed.
- After setup, do not use Pause-IR, Pause-DR or Test-Logic-Reset.
- A read returns its data in the next DPACC or APACC scan. After every read, read RDBUFF (DPACC, RnW 1, A[3:2] = 3) to get the data.
- When the ACK of a scan is WAIT, the target has ignored that scan and its data bits have no meaning. Send the same access again (IR scan and DR scan, all fields the same) until the ACK is OK/FAULT. This is also true for the RDBUFF read. No more than a few WAIT answers come in a row.

## Rate
Any TCK rate within the limits below (at most 10 MHz).

## Timing (measured at the pins; 1 clock is 16.67 ns at 60 MHz)
The reference manual gives no JTAG timing. These limits are those of this bench.
- TCK high and TCK low: at least 50 ns (3 clocks) each.
- TMS and TDI set-up before TCK rises: at least 1 clock. Hold after TCK rises: at least 1 clock. They must not change in the same clock as a rising edge.
- TDO is valid 2 clocks after the falling edge of TCK.

## Transactions
`transact` takes one dict per transaction. `a` is A[3:2] as an int from 0 to 3, `value` is a 32-bit int.
- `{"op": "idcode"}`: IR scan with IDCODE, then its DR scan.
- `{"op": "dp_write", "a": A, "value": V}`: one DPACC write.
- `{"op": "ap_write", "a": A, "value": V}`: one APACC write.
- `{"op": "dp_read", "a": A}`: one DPACC read, then the RDBUFF read.
- `{"op": "ap_read", "a": A}`: one APACC read, then the RDBUFF read.

Each of these accesses is repeated as long as it is answered with WAIT. No other scans are allowed.

The test sends thirteen, in this order: idcode; a write to CTRL/STAT (`a` 1), a read of it, a write to SELECT (`a` 2); writes to CSW (`a` 0), TAR (`a` 1) and DRW (`a` 3) of the access port; a read of DRW; a write to TAR; a read, a write and a read of DRW; idcode. The memory addresses and data are chosen at random.

## transact and waits
- `idcode` returns the 32-bit ID code of the Cortex-M3 TAP as an int.
- `dp_read` and `ap_read` return the 32-bit data as an int, without the ACK bits.
- `dp_write` and `ap_write`: the return value is ignored.

## Allowed gaps
TCK may stay low or high for any time, in any state.

## Run
The bench runs for at most 6000000 clocks (100 ms). The run ends 2000 clocks after the last transact returns. At the end TCK must be low and the TAP controllers in Run-Test/Idle.
