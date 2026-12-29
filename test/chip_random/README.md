# Random tests of the whole chip

These tests drive the pins of `lyrebird_top`, the RTL of the submitted chip, with random host traffic. They look for three kinds of error: the chip differs from the golden model, a word is lost or changed between the host and an engine, or engine 0 disturbs engine 1.

## What is checked

| Program | Stimulus | Verdict |
|---|---|---|
| `campaign1.py`, case A | random instructions, registers, rings and host frames; reset and `ena` at random clocks; random power-up memory | lockstep |
| `campaign1.py`, case B | programs that echo or forward words; random and aborted frames; chaining, unchaining and reloads | lockstep and scoreboard |
| `campaign1.py`, case S | a host push and a word from engine 0 reach engine 1 within a few clocks of each other | lockstep and scoreboard |
| `directed.py`, `dmem`, `pc`, `busy`, `step` | memory bursts across address 511 and the ends of rings; PC wrap at 255 and extreme `.wrap` values; more memory requests than the slots allow; restart and step in one command | lockstep, and expected values worked out in the test |
| `directed.py`, `same` | push, pop, IRQ, timeout and RESYNC in the same clock | lockstep; the test fails if one of the listed pairs never fell into one clock |
| `directed.py`, `change` | the host empties the engines with the procedure in `docs/host.md`, then chains, unchains or reloads | lockstep, and no word may be lost |
| `directed.py`, `early` | the same changes without that procedure | lockstep, and words end up where `docs/host.md` says |
| `isolation.py` | pairs of runs in which only the contents of engine 0's frames differ | engine 1's pins and popped words are identical; run X is also in lockstep |

**Lockstep** means that every output pin of the RTL (level and output enable) equals the golden model in `sw/lyrebird` on every clock.

**Scoreboard** means a verdict that does not use the model. It uses only the frames that the host sent and the outputs of the RTL. It checks that each word comes back once, in order and unchanged, and that memory outside the rings keeps its contents.

## Isolation

Runs X and Y have the same power-up memory, the same frames at the same clocks, and the same program and data for engine 1. Engine 0 gets a different program, configuration, data and run or halt commands. The test compares P4-P7 and P13-P15 on every clock, and each word popped from engine 1.

These outputs are not compared:

- P0-P3, because they belong to engine 0 in this test.
- `IRQ_OUT`, because it reports the flags of both engines.
- MISO outside the words popped from engine 1, because it also carries engine 0's data.

These features are not used, because `docs/isa.md` declares them shared: the IRQ flags, chaining from engine to engine, overlapping rings, and pins driven by both engines.

A pair in which engine 1 shows nothing, or in which engine 0 looks the same in both runs, proves nothing. It is reported as empty and counts as a failure.

## Result

GitHub run 51749510123, commit a11d4c5. All 50 jobs passed. `rtl/` and `sw/lyrebird/` in that commit are the same as on `main` at bca84e0, the RTL of the submitted build.

| Part | Size | Clocks | Failures |
|---|---|---|---|
| `campaign1.py` | 800 seeds (0-799), 1,800 cases | 489,115,704 | 0 |
| `directed.py` | 200 seeds (0-199), 1,215 different cases | 162,314,127 | 0 |
| `isolation.py` | 4,000 pairs (seeds 0-3999), none empty | 1,625,872,016 | 0 |

- All parts together ran 2.28 billion clocks. In 1.46 billion of them every output pin was compared with the model: all of `campaign1.py` and `directed.py`, and run X of each pair in `isolation.py`.
- In `campaign1.py` the host sent 112,874 words to the echo programs and read 112,874 back.
- Case `early` saw 96 words go to the new destination and 268 words discarded, as documented.
- In `isolation.py`, 8,140,093 pin changes and 669,705 popped words of engine 1 were equal in X and Y. In 3,290 pairs engine 0 was also clearly active in both runs: its pins took at least six different states, or it returned a nonzero word. In the other 710 that holds for one run at most.
- The 15 `pc` cases do not depend on the seed. The workflow repeats them in each of its 8 `directed` jobs, so `summary.txt` shows 1,320 cases and 166,027,599 clocks. The table counts each case once.
- Compared with the golden model: 1,464,350,115 different clocks, all equal. This is all of `campaign1.py` and `directed.py`, and run X of `isolation.py`.
- No error was found in the chip.

### Planted faults

`faults.py` changes one line in a copy of the RTL and runs the same tests. It planted 22 faults; 20 were caught and 2 were not. The unchanged chip went through the same steps as a control, once for each table below, and raised no alarm. A fault counts as caught if any check sees it; the tables say which. "First case" is the first case that showed the fault.

| Fault | What is broken | Lockstep, first case | Scoreboard or expected value, first case |
|---|---|---|---|
| `ring_full` | a full RX ring accepts one more word | B 1 | B 1 |
| `ring_wrap` | a ring wraps one word early | busy 0 | busy 0 |
| `ring_peek` | wrong address at the end of a ring during a pop burst | busy 0 | busy 0 |
| `ring_commit` | a pop is not counted if the ring is written in the same clock | busy 0 | busy 0 |
| `ring_priority` | TX and RX rings do not take turns | busy 0 | not seen: no word is lost, only the timing changes |
| `fifo_two_writers` | host and engine 0 write a FIFO in the same clock | S 0 | S 0 |
| `spi_partial_word` | the start of an aborted word is kept | B 0 | B 0 |
| `spi_commit_early` | a pop is counted before the word is sent | busy 0 | busy 0 |
| `spi_stale_word` | a late memory word of an ended read is accepted | **not caught** | **not caught** |
| `chip_irq_order` | set wins over clear for an IRQ flag | same 0 | not checked there |
| `chip_chain_word` | wrong word when a FIFO has two writers | S 0 | S 0 |
| `sync_one_flop` | input synchronizer has one stage | dmem 0 | not seen: only the timing changes |
| `fetch_wrap_top` | `.wrap` ignores the top address bit | pc 1 | pc 1 |
| `fetch_pc_wrap` | PC stops at 255 | pc 0 | pc 0 |
| `fetch_restart` | a stale instruction runs after a restart | step 0 | step 0 |
| `fetch_after_write` | a stale instruction runs after a program write | **not caught** | **not caught** |

| Leak from engine 0 to engine 1 | Pairs that show it, of 200 |
|---|---|
| `leak_restart`: a restart of engine 0 also empties engine 1's FIFO | 172 |
| `leak_ring_word`: a word from engine 0's ring also lands in engine 1 | 172 |
| `leak_slot_blocked`: engine 1's TX ring waits while engine 0 has a word in its RX FIFO | 127 |
| `leak_ring_region`: all ring writes go to the upper half of the memory, where engine 1's rings are | 117 |
| `leak_pins`: engine 1 reads outputs of engine 0 as inputs | 58 |
| `leak_priority`: both engines share one priority bit | 1 (pair 51) |

The two faults that were not caught should not be visible at the pins. A late memory word arrives within a few clocks, and the next SPI header takes at least 32. The host can write a program only while the engine is halted, and starting it takes another frame. This is an argument from the design, not a proof.

`leak_priority` shows in only 1 of 200 pairs. A leak that is as rare as this needs hundreds of pairs to be found.

## False alarms while the tests were written

The tests failed several times before this result. Each time the fault was in the test, and the RTL was not changed.

- **Case B, seeds 12, 15 and 23: missing or misdirected words.** The host changed `RX_DEST` or restarted an engine while the engine still held words. In seed 12, `0xfb900e43` was still in engine 0's RX FIFO when the test declared the engine empty. In seed 15, `0x46d95602` and `0x06c56203` were in that FIFO when `RX_DEST` was rewritten at clock 24,228, and the second went to engine 1, as the new setting says. In seed 23, engine 1 was restarted while it held `0x951e6522` and `0x60221923`, and a restart discards them. The rule was not written down. It is now in `docs/host.md`, under "Words in flight" and "Emptying an engine before a change". The test follows that procedure with SPI commands and reads only. The three seeds now send and read back 145, 137 and 78 words.
- **Isolation, 11 empty pairs.** In seeds 70, 168, 2927 and 3326 the host popped only zeros from engine 1. That is correct: its program uses `pull noblock`, which gives `X` (0 after reset) on an empty FIFO, and the host popped fewer words than there were zeros in front of the data. In the other seven, engine 0 did nothing visible. Both engines now get words before they start, and one run of each pair has an engine 0 program that is known to be active.
- **Isolation, seed 1297: the model stopped.** Engine 0 ran random instructions that broke the CRC rule named under Limits. The pair now runs to its end. Engine 1 did not notice, and the RTL equals the model up to the stop at clock 176,312.
- **Case S, seeds 140, 148, 516 and 696.** Engine 0's word could move sooner than one host frame lasts, so the two could not be brought together. Engine 0 now runs slower in this case.

## Limits

- Lockstep cannot see an error that the model and the RTL share, for example the same misreading of `docs/isa.md`. The scoreboard, the values worked out in the tests, and the comparison of X with Y do not depend on the model for their verdict, but they cover only words, addresses and isolation.
- Cases B, S, `change` and `early` use the model to plan the traffic: the host does not push into a full ring or pop more than a ring holds. A host that ignores the fill level is covered by case A only, in lockstep.
- The RTL is simulated, not the gates, and without delays. `gl-firmware` and `test/sdf` cover the netlist.
- The FIFO depth is 2, as in the submitted chip.
- `docs/isa.md` rules out feeding received bits to the CRC while transmitted bits are pending. If random instructions do this, the model stops. Case A then ends at that clock. An isolation pair goes on to its end, but without lockstep from that clock on. This happened in run X of 1 of 4,000 pairs (seed 1297) and never in case A. Run Y has no model, so it is not checked for this.
- For a program without an idle `pull block`, the chip offers no general way to see that an engine is empty. The procedure in `docs/host.md` does not cover such programs, and this test does not either.
- No directed test covers the last column of the table "Words in flight" in `docs/host.md` (a `SIZE` or `BASE` write while words are in flight).
- Isolation is tested only without the shared features listed above. `formal/f_join.sv` holds the proof.
- Random tests show errors. They cannot show that there are none.

## How to run

In WSL, from the repository root:

```
. scripts/env.sh
bash test/chip_random/run_all.sh quick                         # fixed seeds, about 80 seconds on an idle machine
bash test/chip_random/run_all.sh full                          # more seeds
PYTHONPATH=sw python3 test/chip_random/faults.py ~/scoreboard-build/faults --seeds 40 --pairs 200    # planted faults, the tables above; hours on one core
PYTHONPATH=sw python3 test/chip_random/faults.py ~/scoreboard-build/faults leak_priority --pairs 60  # one fault, a few minutes
```

Set `PYTHON` if the interpreter that has the project installed is not `python3`. Without `. scripts/env.sh`, `verilator` is not on the PATH and the build stops.

The workflow `chip-random` runs everything above on many seeds and is started by hand. Each report holds its seeds and arguments. To repeat one seed, run for example `PYTHONPATH=sw python3 test/chip_random/campaign1.py ~/scoreboard-build/vsim_clean 137 138`.
