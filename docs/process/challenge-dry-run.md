# Challenge dry run (rehearsal, 2026-12-11)

A full pass through [`outsider-challenge.md`](outsider-challenge.md) with a fake pick, using a commit of `main` as a pretend freeze. It exercised every tool. It is a rehearsal of the process, not a result about the chip, and it has one flaw we report below.

- Pretend freeze: commit `dd3f0acf6f7122f5db460f244486f4472b4d7277` (not tagged or released publicly; a real freeze uses a public release).
- Pretend GDS: the `tt_um_polyglot.gds` from a CI `tt_submission` artifact (SHA-256 `3a075d44a342c2c134cfa5f6db5a97cd7b57b9336b64bf53a6645fe6379485ba`), the one-macro stub, not a submission.
- Pick: "Sony SIRC IR" (12-bit). No sigrok decoder exists for it, so the oracle is a decoder written from the SB-Projects timing table that shares no code or constants with the firmware; the test says so.

## Timeline (UTC, from file birth times, shell clocks and git commit times)

| Time | Step |
|---|---|
| 15:08:43 | `test_fw_sirc.py` first written (see flaw) |
| 15:09:30 | `ir_sirc_tx.pasm` first written |
| 15:13:10 | all 7 SIRC tests pass, including the real 60 MHz clock run (one fix on the way: frame period was 46.2 ms, timer reload 73 changed to 71) |
| 15:14:53 | seal written (`seal.json`), OpenTimestamps stamp submitted (`seal.json.ots`, Bitcoin confirmation pending) |
| 15:14:59 | pick commit `e1a274ef...9898` written to `pick-commit.txt` (would be a public issue comment) |
| 15:15:44 | reveal: `verify_pick.py` prints "MATCHES the commit"; commit `4d85ed3` (hash after rebase onto main) |
| 15:15:45 | firmware, test and tools committed (`34d2b79`, hash after rebase onto main) |

`verify_no_rtl_change.sh dd3f0ac HEAD` reported `rtl`, `src` and `info.yaml` byte-identical at the freeze and at every commit after it (it prints the tree hashes), and listed only firmware, test, script and docs files as changed. `seal_gds.py verify` reported "seal OK" for the GDS.

## The flaw, stated plainly

The SIRC firmware and test were written **before** the seal and the pick commit, because the kit's tools were developed alongside it. So the dry run does **not** give a valid pick-to-pass time. What it does give: from creating the test file to all tests passing took 4 min 27 s of work for a 43-instruction firmware with one timing fix, and that is the size of effort a simple pulse-position protocol costs, but a real run must measure from the reveal comment, which is why steps 3 and 5 of the protocol say so. In the real run the commit goes public first.

## What the dry run found

- The tools work end to end on a fresh clone: seal, verify, commit, reveal, no-change check.
- OpenTimestamps works without an account (`pip install opentimestamps-client`, `ots stamp seal.json`); the proof is pending until Bitcoin confirms.
- The SIRC firmware (`sw/firmware/ir_sirc_tx.pasm`, tests `sw/tests/test_fw_sirc.py`): demodulated level, no 40 kHz carrier; 12 bits, command then address; 45 ms frame period within 1 %; 2400/600/1200 us pulses within 2 % at both a 1 MHz pretend clock and the real 60 MHz clock.
- Limits: the oracle is our own decoder from the spec, so it is weaker than a third-party one; the carrier is not generated.
