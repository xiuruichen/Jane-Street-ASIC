# Results of the invented round

Scored on 2026-12-27 (UTC). The [procedure](procedure.md) was pushed before the first protocol was invented, the [hashes of all tests](seal.json) before the draw, and the [hashes of the firmware](try1.sha256) before the tests were opened for scoring.

**First score: 23 of 32.** It stays, as the procedure demands.

**All nine fails come from one fault in the comparison of the bench. With the fault corrected, the same 32 submissions, unchanged, all pass: on the RTL and on the netlist of `v6-closes`, with three different contents of the data memory.** No firmware was repaired, and nothing in the chip, the assembler or the model was changed.

In each of the nine, the sealed test had accepted what the chip model did on the wires. The step after it failed, in which the RTL must repeat all 24 pins of the model on every clock.

## The fault in the bench

The data memory of the chip is not cleared at power-up. The bench imitates this: it fills the memory of the model with random words. The replay program fills the memory of the RTL with random words too, but with others. When a word that nobody has written reaches the SPI output, the two sides must differ, although both are right.

This happens even in a correct read. During the last bit of a `READ_DMEM` the chip already puts the first bit of the next word on MISO, before the host raises CS_n. The host never samples that bit. In seven of the nine fails the first difference is this bit. In the other two (p05 and p50) the host had read a whole block of memory, of which the last words were not yet written. Its code goes through the block in order and stops at the end mark (p05) or at the first good answer (p50), so it does not use the words after that. The replies passed the test with all three memory contents.

The organiser wrote this bench and did not notice the fault before the round. The pilot run did not reveal it.

**How this was checked.** [`same_memory.py`](../../../scripts/challenge/invented/same_memory.py) repeats the judged run, with the same exchanges and the same peer. The only change is a prefix for the replay, in which an SPI host writes the starting contents of the model's memory into the chip.

| Check | Runs | Result |
|---|---|---|
| Same contents in model and chip, RTL | 32 protocols, 3 contents | 96 of 96 pass |
| Same contents in model and chip, netlist of `v6-closes` | 32 protocols, 3 contents | 96 of 96 pass |
| Control: every word inverted in the chip | the 9 failed runs | all 9 fail again, on both |

Each run was replayed with three seeds for the power-up state of the flip-flops. The control also differs for six runs that had passed: they show an unwritten bit too, and it was equal by chance. The correction was made after the scores were known, which is why both numbers are given. Raw output: [first score](scoring/first-score.txt), [first score on the netlist](scoring/first-score-gl.txt), [same memory](scoring/same-memory.txt).

## The 32 protocols

"send" and "receive" are one way. In "ask" the chip starts each exchange and acts on the answer. In "serve" the peer starts, and the chip has to receive, decide and reply in time. The numbers of instructions are for each program file of a submission; an engine holds 256.

| Id | Protocol | Kind | Instructions | Exchanges | Clocks | First score | Same memory |
|---|---|---|---|---|---|---|---|
| p43 | DOSELANE: link between a dosing console and a dosing head | serve | 209 + 195 | 12 | 302,460 | pass | pass |
| p35 | PLEDGE: a dosing link between a controller and a reagent cartridge | ask | 244 + 158 | 12 | 539,006 | **fail** | pass |
| p01 | Castwalk: pattern feed for a knitting carriage | send | 18 | 11 | 250,454 | pass | pass |
| p32 | STILE: stepwise transfer from a meter that may stall | receive | 77 | 12 | 256,614 | pass | pass |
| p18 | HOPLINE: one-way telemetry over two hopping lines | send | 11 | 10 | 235,336 | pass | pass |
| p50 | OSTLER: power lease link | ask | 173 + 72 | 10 | 296,104 | **fail** | pass |
| p11 | LADLE: link between a dosing hub and a metered cartridge | serve | 131 + 71 | 10 | 217,316 | pass | pass |
| p31 | SKIVE: one-way telemetry from a rotating shaft | receive | 14 + 8 | 12 | 380,418 | **fail** | pass |
| p49 | SEPTAL: seven-way stepped parcel link | receive | 11 | 10 | 265,862 | pass | pass |
| p05 | Selvedge link: a yarn-tension head on a loom | serve | 232 + 82 | 12 | 284,358 | **fail** | pass |
| p48 | CISTERN: a one-wire stock ledger for reagent cartridges | serve | 255 + 102 | 12 | 311,616 | pass | pass |
| p04 | Dramline: drawing doses from a smart cartridge | ask | 163 + 61 | 8 | 239,584 | pass | pass |
| p15 | Triptych head link | serve | 223 + 255 + 1 | 12 | 297,880 | pass | pass |
| p37 | RONDEL: one-wire telemetry from a turning spindle | receive | 37 | 12 | 223,200 | pass | pass |
| p07 | LARDER: a stepped two-way link for refill cartridges | serve | 141 + 54 | 11 | 209,042 | pass | pass |
| p36 | PLAIT: load-pin broadcast link for cranes | receive | 20 | 12 | 206,406 | pass | pass |
| p41 | HAGGLE: a bargaining link between a controller and a dosing pump | ask | 103 + 92 | 9 | 267,220 | pass | pass |
| p29 | Carousel Link: one-wire link between a filling station and its dosing heads | serve | 243 + 157 | 12 | 308,866 | pass | pass |
| p17 | SLUICE: a link between an irrigation host and a four-gate valve head | serve | 225 + 168 | 12 | 287,724 | pass | pass |
| p20 | HAGGLE: power bargaining on one wire | ask | 229 + 155 | 12 | 440,044 | **fail** | pass |
| p27 | MOORLINE: one-way mooring-line reports over two stepping lanes | send | 44 | 10 | 105,558 | pass | pass |
| p23 | Larder Link | ask | 173 + 67 | 8 | 305,928 | **fail** | pass |
| p34 | Quintflip: one-way reports over five flipping wires | send | 21 | 10 | 49,560 | pass | pass |
| p45 | PLAIT: one-way telemetry over two plaited wires | send | 27 | 10 | 63,614 | pass | pass |
| p13 | TENDRIL: link between a dosing controller and a reagent pod | ask | 68 + 89 | 9 | 418,122 | **fail** | pass |
| p08 | PARLEY: power bargaining between a supply station and a load | ask | 79 + 95 | 9 | 190,144 | pass | pass |
| p40 | TARN: a ring-stepped link for dosing heads | serve | 256 + 232 | 12 | 387,936 | pass | pass |
| p09 | Cellarwalk: the link between an analyser and its reagent cartridge | serve | 189 + 78 | 12 | 272,600 | **fail** | pass |
| p02 | TALLYRUN: a one-wire stock link | serve | 255 + 59 | 12 | 356,612 | **fail** | pass |
| p46 | PINCER: order link between a dosing controller and a pump head | ask | 92 | 8 | 456,758 | pass | pass |
| p33 | TURNSTILE: link between a dispenser and its liquid pods | serve | 236 + 45 | 12 | 465,432 | pass | pass |
| p38 | QUARTERDECK: a power-budget link | serve | 204 + 134 | 12 | 268,666 | pass | pass |

Together: 347 exchanges and 9,160,440 clocks per pass over all protocols.

## Search of the author's log

The author was one session with 431 tool calls. [`search_log.py`](../../../scripts/challenge/invented/search_log.py) listed 54 of them, and the organiser read each one ([output](scoring/log-search.txt)).

- None opened a file outside the author's folder. One tried to, a read of the output of the session's own background task, and was refused. Most hits are a method called `drive`, a variable called `sealed` and `..` inside a printed range.
- The search for text of the sealed files found 78 of 11,473 lines in the log. All 78 appear first in something that the author wrote, none in the output of a tool. They are short lines such as a list of wire names, which follow from the sheet and the common bench.
- Eleven calls were refused by the permission settings of the session: the read above, and ten commands that work on the author's own files (writing a program or its test, running it, submitting it). None of them names the tests, the key or the project.
- The files of the kit had the same hashes at the end as at the start.

## What weakens this result

- The same AI model invented the protocols, checked them and wrote the firmware, and the project ran the round itself. An independent round would be stronger.
- The author's Python could have opened files outside its folder. Only the log shows that it did not. The tests were encrypted meanwhile, but a session that looked for the key could have found it. Details: [isolation.md](isolation.md).
- Nobody can prove that a protocol is new. The second readers named the closest published protocol for each one, from memory and without a search. For many, the way of signalling is of a known kind: a two-phase handshake, a code like that of MIPI C-PHY, or pulse widths as in SAE J1850. The messages and rules on top are what was invented.
- Some subjects repeat: reagent cartridges, dosing and power bargaining occur several times, and two pairs share a name. The signalling follows the grid and differs.
- The draw was later than first planned, because the sessions stopped at usage limits. The procedure had a rule for this case.
- The author's session was stopped once, 15 minutes after its start, when the computer ran out of memory. It was continued two minutes later as the same session.

## Files

[Sheets](sheets), [all 50 protocols with tests and reference devices](sealed), drawn or not, and [all submissions](submissions). The workflow [`invented-round`](../../../.github/workflows/invented-round.yaml) checks all published hashes and repeats the 32 corrected runs, with one of the three memory contents, on the RTL and on the netlist ([run 52055563843](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/52055563843)). To repeat one run, from the top of the repository, with Verilator 5 and the Python package `pytest` installed:

```
scripts/challenge/blind/build_replay.sh /tmp/replay
R=docs/process/invented-round
PYTHONPATH=sw python3 scripts/challenge/invented/same_memory.py $R/sealed/p43 $R/submissions/p43/try1 --sim /tmp/replay/rtlsim \
  --randomness $(python3 -c "import json; print(json.load(open('$R/draw.json'))['randomness'])")
```
