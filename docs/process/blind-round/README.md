# Blind round: protocols drawn after the design was fixed

The outsider challenge ([`outsider-challenge.md`](../outsider-challenge.md)) needs people. This round needs none: the pool, the rules and the pass criteria below are committed first, and a public random beacon that did not exist yet picks the protocols. Results, failures included, will go in `results.md` next to this file after the draw.

## What is fixed

- **The chip.** `rtl/`, `src/` and `info.yaml` as at tag `v5-closes`. `scripts/challenge/verify_no_rtl_change.sh v5-closes <commit>` checks it.
- **The pool.** All 111 protocol decoders of Ubuntu 24.04's `libsigrokdecode4` 0.5.3-4build3, each in exactly one list of [`pool.json`](pool.json). We did not choose that catalogue's contents.
- **The draw.** drand quicknet round 35064333, due at 2026-12-23 03:26:03 UTC. [`blind_draw.py`](../../../scripts/challenge/blind_draw.py) turns it into the list. Anyone can repeat it.

## Who is excluded, and why

| Reason | Count | Rule |
|---|---|---|
| Already covered | 64 | Firmware or a test for it was in the repository at this commit. Counting it would not be blind. |
| Not a protocol | 8 | Measurement and helper decoders: counters, filters, timing statistics, signature analysis. |
| Too many pins | 4 | The bus needs more signals than the chip's 16 protocol pins, or more outputs than its 11. No firmware can fix that. These are limits of the chip, not passes. |

That leaves 35 eligible, in two strata:

- **wire** (8): the decoder reads raw pins, so the signalling itself is new to us. **All of them are attempted.**
- **device** (27): the decoder sits on a bus we already speak (SPI, I2C, UART, 1-Wire, JTAG, MDIO), so what is new is the device's command set. This is an easier test, and it is reported separately. **8 are drawn.**

## Rules

1. One AI agent (the judge) writes the test for a drawn protocol from its public specification and the sigrok decoder. The SHA-256 of the test is committed before the firmware is submitted.
2. Another agent (the author) gets the protocol's name and public specification, and this repository's ISA and host documents. It does not see the judge's test or the decoder's source.
3. **First-try pass:** the first firmware submitted passes the judge's test unchanged.
4. **Pass after repair:** at most three more submissions, each after seeing only the failure output. After that it is a **fail**.
5. A pass needs all of: the firmware assembles within one chip load (two engines, 256 instructions each); the sigrok decoder reads back exactly the expected content of at least three different transactions with payloads derived from the draw's randomness; where the specification gives timing limits, the pin trace meets them; and the same run passes on the RTL in Verilator in lockstep with the model.
6. If the judge's test contradicts the specification, it may be corrected once. The correction and the clause it rests on are recorded.
7. No protocol is replaced, dropped or redrawn. One that cannot be tested counts as a fail, with the reason.

## Limits of this test

- Author and judge are instances of the same AI model, so a shared misreading of a specification can pass. The sigrok decoder is the independent part.
- The author may know these protocols from training. "Blind" means that neither the chip nor our firmware was written with them in view, not that nobody had heard of them.
- Everything runs in simulation.
