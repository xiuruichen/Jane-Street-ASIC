# The invented round

The [blind round](../blind-round/README.md) used protocols that exist. A language model may know them from its training. This round uses protocols that nobody has published, because they are invented for it. It asks one question: can firmware for the finished chip be written from a description alone, for a protocol that did not exist when the chip was frozen?

This page was pushed before the first protocol was invented.

## What this round does not show

- **Inventor, second reader and author are the same AI model** (Claude Opus 5.6), in separate sessions that do not share any text except the files named below. A habit of that model can be in all three.
- **The project runs the round itself.** The organiser is another session of the same model and knows the chip, the firmware and the tests. It wrote the wire limits, the grid and the bench. It writes no firmware and gives no hint.
- The protocols keep within the [limits of the wires](limits.md), which were chosen with the chip in mind.

## Who sees what

| Role | Gets | Never gets |
|---|---|---|
| Inventor, one session per protocol | [inventor-brief.md](inventor-brief.md), the wire limits without their sources, one row of the grid, `wires.py`, `softbench.py`, and the output of `validate.py` | The name of the project or chip, its documents, that firmware will be written, other protocols |
| Second reader, one session per protocol | [reader-brief.md](reader-brief.md), first only the sheet, later also the test | The same, and the inventor's reference device |
| Author | The sheets that were drawn, `isa.md`, `pasm.md`, `host.md`, the assembler, the chip model, the bench | Tests, reference devices, the repository's firmware, sessions of the other roles |
| Organiser | Everything | |

Inventors and readers run without a shell and without network access. Their file tools are confined to one folder that lies outside the repository and outside any home folder. The organiser runs their files and returns the raw output of `validate.py`.

## Frozen versions

Assembler, chip model, RTL and documents: commit `34aab3a` for the whole round. Its `rtl/`, `src/` and `sw/lyrebird/` are identical to those of `f8f9cbb`, the source of the layout `v6-closes`.

## Inventing

- [`grid.json`](grid.json) holds 50 rows, made by [`make_grid.py`](../../../scripts/challenge/invented/make_grid.py) from balanced lists and a fixed seed. Every row is one protocol. 36 rows are two-way exchanges, and in 19 of these the peer starts and the chip has to receive, decide and reply in time.
- Each inventor writes a sheet for the author, a test (`judge.py`) with the peer, a reference device, and at least six planted faults.

## Checks before sealing

1. The test accepts the reference device with nominal, shortest and longest allowed timing (6 seeds each) and with random timing (20 seeds).
2. It refuses each planted fault, for the reason that the inventor stated beforehand, and it refuses a device that does nothing.
3. The second reader builds a device of its own from the sheet alone. The test must accept that device too.
4. The second reader then compares sheet and test, lists every contradiction, and names the published protocol that comes closest.
5. The inventor repairs the sheet or the test, and the checks run again. The organiser never edits a sheet or a test.

A protocol may be discarded only before sealing, and only because
- the checks still fail after 8 repairs,
- a contradiction between sheet and test remains,
- it breaks the wire limits or its row of the grid, or
- it is a published protocol, renamed or slightly changed.

"This looks hard for the chip" is not a reason. Every discard is published with its reason. Nothing is invented to replace it.

## Seal and draw

- **Seal:** one commit with the SHA-256 of every sheet, test, reference device and reader's device. The sheets themselves stay unpublished until the draw.
- **Draw:** drand quicknet round **35139412**, due 2026-12-25 18:00:00 UTC. If the seal is not on GitHub 15 minutes before that, the round is the first one due at 00:00, 06:00, 12:00 or 18:00 UTC that leaves these 15 minutes.
- **Order:** ascending SHA-256 of `lyrebird-invented-v1|<randomness>|<id>`. The first 22 two-way protocols and the first 10 one-way protocols in that order are attempted, 32 in all, in the common order.
- [`draw.py`](../../../scripts/challenge/invented/draw.py) fetches the randomness, checks it, checks the hashes, and only then publishes the drawn sheets.

## Scoring

- The author submits `try1` for each protocol without having seen any verdict on it. **The first run of `try1` is the score.** There are no replacements: a protocol without a submission is a fail.
- [`chip_run.py`](../../../scripts/challenge/invented/chip_run.py) runs the submission on the chip model. Contents and peer timing come from the drand value, so nobody knows them in advance. It applies the test and then replays all 24 pins on the RTL, which must match on every clock.
- Every pass is replayed the same way on the netlist of `v6-closes` (SHA-256 `a74e8d46...`).
- After a fail the author gets the text of the complaint and nothing else. At most three repairs follow. They are reported apart from the score.
- If a test or the bench itself breaks, or a test contradicts its sheet, that is published, and the first score is not changed.
- All results are published, failures included, with all tests, undrawn protocols, submissions and the search of the author's log for forbidden reads.
