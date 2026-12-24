# How the round is run

Written after the draw and before any test or firmware existed. The [rules](README.md) say what counts as a pass. They do not say how a test and a firmware that have never met can be connected. This page settles that, the same way for all 16 protocols. It loosens no criterion.

## Order

1. All 16 tests are written, one after the other, before the first firmware.
2. The SHA-256 of every `judge.py` and the text of every request sheet are pushed in one commit.
3. The firmware is written in draw order. Nothing learned from one protocol changes the test of another.

Step 2 is done: [`judges.sha256`](judges.sha256) holds the 16 hashes and [`sheets/`](sheets/) the 16 request sheets. The tests themselves are published with the results. On Dec 24 each test accepted legal waveforms for at least 20 random draws and rejected its planted faults.

## What the author gets

- The request sheet `sheet.md`: the public specification, pin numbers, signal polarity and pull-ups, bit rate, the fields of a transaction, and what `transact` must return. It holds no hints on how the test decides.
- An exported kit: `docs/isa.md`, `docs/pasm.md`, `docs/host.md`, the assembler, the Python model and [`harness.py`](../../../scripts/challenge/blind/harness.py). **The kit holds none of the repository's existing firmware or tests.**

The author may simulate against peers of their own before submitting, and may read public specifications. They may not read the judge's files, any sigrok decoder or its web copy, or this repository's firmware, and may not run `sigrok-cli`. The agent's command log is searched for these after each run, and the result is published.

The author works in a folder outside the repository, which holds only the kit and the sheets, and starts from [`author-brief.md`](author-brief.md).

## What the author submits

`.pasm` files and one `adapter.py` with `setup(kit)` and `transact(kit, txn)`. The adapter plays the user's host computer: it reaches the chip only over the SPI host pins, and it can load programs only in `setup`, so all transactions run on one chip load.

Unless the sheet says otherwise, the chip is the controller or transmitter, and the test models the other side. Data read from a peer must come back through the chip.

## What the judge must show first

- The test accepts a waveform built from the specification, and rejects corrupted ones.
- The time base is the real one: 60 MHz clock, real bit rates.
- If only the decoder's source describes the protocol, it cannot be tested and counts as a fail (rule 7).

## Verdict

[`blind_run.py`](../../../scripts/challenge/blind/blind_run.py) runs the submission on the model, applies the judge's test, and replays all 24 pins on the RTL with random power-up state. [`build_replay.sh`](../../../scripts/challenge/blind/build_replay.sh) builds that RTL simulator, and [`score.sh`](../../../scripts/challenge/blind/score.sh) scores every new submission. A chip changed behind its pins fails. The author of a failed submission gets the text after `FAIL:` and nothing else.

If the judge's test itself crashes, or the bench does, that is not a submission. It is repaired and recorded.

The assembler, model and RTL stay at commit `b03212f` for the whole round.
