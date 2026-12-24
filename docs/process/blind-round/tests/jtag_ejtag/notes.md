# jtag_ejtag judge notes

## Sources
- MIPS EJTAG Specification rev. 6.10, MD00047 (`~/blind-refs/specs/ejtag.txt`): instructions and registers 4.2 to 4.5, processor accesses 4.6.4, TDO level 11.6.3, timing Table 11.6.
- Readback: sigrok `jtag` and `jtag_ejtag` from libsigrokdecode 0.5.3, used as the oracle only.

## Choices
- The bench is a 32-bit processor after reset. CONTROL ignores writes until Rocc is written 0. EjtagBrk starts Debug Mode. Then seven word accesses follow: two fetches from FF200200h (the debug exception vector) and five loads and stores in random order.
- An access becomes pending after a drawn number of CONTROL scans, 0 to 3. At least two of the seven have to be polled for. Counting scans and not time makes the test independent of the TCK rate.
- Undefined values are random: Psz and PRnW without a pending access, ADDRESS without one, DATA in a load.
- FASTDATA, ALL, DMA and PrRst are not used.

## Limits
Table 11.6, rounded up to whole clocks: TCK cycle 25 ns, high 10 ns, low 10 ns, set-up 5 ns, hold 3 ns, TDO delay 5 ns.

## Decoder
- It handles Update-DR before it has the bits of that scan, so it looks at a CONTROL scan only when the next CONTROL scan ends. The run therefore ends with one more CONTROL scan.
- For the same reason it takes a DATA scan just before a CONTROL scan for a CONTROL scan. It then prints a false access when bit 18 is 0 on TDI and 1 on TDO. Bit 18 of what the target sends in a DATA scan is therefore always 0. The other 31 bits are random.
- The `jtag` decoder it sits on inserts a bit when a scan passes through Pause and back to Shift. The sheet excludes the Pause states.
- Only the class `pracc` is compared (kind, address and data of each access). The other scans are checked on the pins.

## Selftest
`python judge.py` accepts nine legal waveforms and rejects 25 planted faults. The decoder alone notices one inverted data bit. `python judge.py --seeds` accepts 20 random draws.
