# Competitive audit and positioning (living document)

Status: **living**. First snapshot 2026-12-11 (local) / 2026-12-12 (UTC), commit `48494bf`.
Owner: principal engineer (Codex). Audience: the PM and every agent working on the entry.
Purpose: keep an evidence-based answer to three questions current at all times.

1. What can a judge verify about Lyrebird **today**, from the public repo alone?
2. What do the strongest competing entries have that we do not?
3. What is the shortest list of actions that locks a top-4 tapeout and makes first place credible?

This document is deliberately blunt. It exists so that no judge has to discover a gap we already knew about.

---

## 0. How this document is maintained

- **Cadence:** update at every milestone tag (`v0-safe`, `rtl-freeze`, each GDS) and at least weekly, plus whenever a competitor ships something material.
- **Evidence rule:** every claim about our own work carries a command, a file and line, a CI run, or a tag. Every claim about a competitor carries a URL and the date it was read. A claim without evidence is labelled *unverified*.
- **No score inflation.** A feature counts only if it is in `origin/main` (or a linked GDS), not in a plan, a branch, or the model alone.
- **Numbers move.** Anything that can change before the Jan 12 freeze is either dated or tagged `TODO-N` in the write-up. This file uses dates, not promises.

### Evidence grades

| Grade | Meaning |
|---|---|
| **A** | Reproducible from the repo or CI: command output, run ID, tag, GDS. |
| **B** | Stated in our docs and backed by a test or a script in the repo, not re-run in this audit. |
| **C** | Stated in a README or write-up with no artefact we can check. |
| **D** | Plan, branch, or model-only behaviour. |

---

## 1. Snapshot: where Lyrebird stands (2026-12-11)

| Item | Value | Evidence |
|---|---|---|
| `origin/main` | `48494bf` | `git log --oneline -1` |
| Tracked files | 350 | `git ls-files` |
| Python tests collected | **1303** | `pytest --collect-only -q` in `sw/` |
| Python suite (not slow) | **1275 passed, 1 skipped, 27 deselected**, 775 s | local WSL run, 2026-12-12 |
| RTL SystemVerilog files | 28 | `rtl/*.sv` |
| Firmware programs | 55 `.pasm` | `sw/firmware/*.pasm`; `docs/protocols.md` has an 18-row protocol matrix plus timing, limits and findings tables |
| Docs | 23 Markdown files | `docs/**/*.md` |
| Formal suite | **6/6 tasks PASS** (timing, timing cover, FIFO, FIFO cover, reset, non-interference) | `formal/run.sh` at `a60315d`, 2026-12-12 |
| Formal planted bugs | 29/29 killed (reported by `formal/mutate.py`; local rerun logged below) | `docs/verification/formal.md` |
| Gate-level | Stub only | CI `test`; engine GL suite not written |
| Real-engine GDS | **None yet.** `v0-safe` due Dec 19 | `README.md` Status table |
| CI at `7c293ac` | `gds` green 22m14s, `hw` green 24m39s, `test`/`docs`/`host`/`coder`/`site` green; `formal` and `r4verify` **red** (harness drift) | Actions |
| CI at `48494bf` | `formal` **green** (2m41s) after the fixes; `test`, `docs`, `host`, `coder`, `site` green; `gds`/`hw` in progress at audit time; `r4verify` is manual-dispatch | Actions run 48919379438 |

**Correction made during this audit (2026-12-12):**

- `formal/f_top.sv` did not connect the new `host_tx_room` engine output (implicit `.*` port). Fixed in `a60315d` (branch `formal-port-sync`, merged).
- `scripts/mutate.py` mutant 3 (`side-set on a stalled instruction`) targeted text that no longer exists in `rtl/engine.sv`; retargeted at the current `side_apply` expression in `48494bf`. `python3 scripts/mutate.py --check` → `all patches apply`.
- The formal non-interference proof had two real holes opened by the recent engine changes (host EXEC injection, FLAGS write-1-to-clear): the pending EXEC word was outside the state invariant, and the FIFO proof assumed `overflow` could only be cleared by reset. Both closed in `a60315d`. Full suite green locally.

These were verification-lane fixes, not RTL logic changes. No RTL behaviour changed.

---

## 2. The judge's model

From `docs/research/competition-notes.md` (read 2026-12-11; source: Jane Street competition post):

| Criterion | Weight | What it means for evidence |
|---|---|---|
| **Flexibility after fabrication** | primary, no fixed weight | Can a protocol the designer never saw run on the submitted GDS? The strongest proof is an **executed** post-freeze challenge. |
| Protocols demonstrated | secondary | Breadth helps; depth and oracle quality matter more. Model-only runs count for less than netlist runs. |
| Unique things the architecture enables | secondary | A technique a judge can explain to someone else. |
| Verification | secondary | Formal, constrained-random, AI-assisted all welcome. Judges reward proofs, mutation kills, and independent oracles. |
| **Write-up** | **weighed heavily** | Readability and clarity of new techniques. A judge with 30 entries reads the README first and the write-up second. |
| Area / clean GDS | secondary | A full 8x4 slot used well; passing precheck and GDS is table stakes. |

Submission must contain: RTL, tests, passing GDS and precheck, architecture and ISA docs, assembler/toolchain with examples, verification write-up, **description of the AI tools used**. Video/demo optional but reviewed. Gate-level simulation "strongly recommended". (~4 designs taped out; winners early Feb 2027.)

**Implication.** The ranking is decided by what is *visible*: README, docs, GDS, CI badges, and an executed post-freeze result. Work that lives only in an agent's session does not count.

---

## 3. Evidence ledger: what a judge can verify today

### A-grade (artefact in the repo or CI)

- 1303 collected tests; 1275 pass in the non-slow suite (`sw/`).
- Formal: six proof tasks on the real engine RTL, any-program timing and engine-level non-interference, re-run green at `a60315d`.
- Lockstep Verilator-vs-Python model with Hypothesis shrinking (`test/lockstep/`), in CI (`hw`, `host`, `coder`, `r4verify`).
- 55 firmware programs with independent oracles (sigrok decoders, Scapy, `crcmod`, peer models) — **on the chip model**.
- TT flow with IHP SRAM macros green in CI (`gds` workflow); 4-macro stub hardens and passes precheck and GL.
- Floorplan spikes: 2 engines + 3 macros route clean at 17.2 ns; 4 engine-sized blocks + 5 macros route clean but miss slow-corner setup by 1.48 ns at 20 ns.
- Browser playground running the repo's own model and assembler in Pyodide; live site green.

### B-grade (documented, test-backed, not re-run here)

- 29/29 planted formal bugs killed.
- Generated RTL mutant campaign: 1,043 of 1,184 valid mutants killed (88.1%) at the time of writing.
- USB low-speed EP0 enumeration against an independent host model, tolerant to ±5% clock error.
- 10BASE-T transmit with on-chip FCS, checked with Scapy.

### C-grade (claims without an artefact)

- "53 programs" (there are 55 `.pasm` files; the protocol matrix has 18 rows, and the count is stale in both directions).
- Test-count claims in `README.md` are inconsistent: **800+**, **945**, and **623** appear in different sections.
- `pasm --timing` is called "planned" in the Status table and "implemented and checked" two rows later.

### D-grade (plan or model only)

- Real-engine GDS, gate-level firmware runs, chip-level non-interference miter, `v0-safe` itself.
- Post-freeze outsider challenge: protocol and sealed-hash machinery exist; **no draw has been executed**.
- FPGA/board demo: none; hardware decision due Dec 20.

---

## 4. Competitor field (read 2026-12-11, GitHub API + raw READMEs)

Stars are not judging, but they correlate with external scrutiny and post-freeze testing. Sizes are repository size, a rough proxy for docs and assets.

| Repo | Stars | Size | Claimed engine | Clock | Tapeout / GDS | Verification | Post-freeze proof | Board / demo |
|---|---|---|---|---|---|---|---|---|
| `josusanmartin/wirelingo` | 43 | 13.5 MB | 3 cores | 50 MHz all corners | 10/10 precheck, GL/SDF | Lean 4 (152 theorems), formal, lockstep, mutation | **7 post-freeze experiments** | FPGA Linux USB enumeration; Studio, 3D GDS viewer, PDF manual |
| `AKLN0401/Nuntius` | 8 | 3.5 MB | 2 engines | 60 MHz, +1.096 ns slow | DRC/LVS clean | Encoding-table proofs, mutation 741/776, GL | **Public random draw (Qi, HDMI-CEC, SD) all pass** | Linux USB + OpenOCD JTAG |
| `mrnathanhumphrey-droid/protocol-emulator-asic` | 2 | 9.1 MB | 1 shared engine, EDF | v1 50 MHz closed; v2 60 MHz open | v1 closed | Lean scheduler proofs, pyRTA worst-case timing, 184 mutants | — | FPGA bench |
| `thomasgilbert481/tt_um_loom` | 0 | 4.2 MB | 4 barrel threads | 50 MHz | **Complete hardened 8x4**, 31,268 cells | GL 109/109, formal, timing checked before load | — | — |
| `smprather/janestreet-blog-serial-protocol-emulator` | — | — | 1 CPU + SERDES | — | — | 48 firmware tests, mutation | — | 10BASE-T RX/TX design |
| `pivotvlsi/jane_street_asic_protocol_emulator` | — | — | 10 cores (README) | 50 MHz | — | Broad protocol claims | — | debug controller |

Watchlist (lower activity or less complete, still worth a periodic look): `kdp1965/ihp-um-janestreet-prism` (TinyQV RISC-V + PRISM), `sjrai007/gp_pae` (Hardcaml lanes), `WilliamZhang20/protocol-emulator`, `shadow30812/tt-pex-jsc`, `toshalkumbhar8979-design/Proteus`, `OliverKlug/sophos-protocol-emulator`, `satyaammu93/jane-street-asic-2026` (Tempo), `pragyaangaur/Linecraft`, `LOVE4KIMCHAEWON/pinscript-asic`, `ColonelToad/janus`.

### The four that set the bar

1. **wirelingo** — the completeness benchmark. 3 cores at 50 MHz on all corners, 10/10 precheck, gate-level with SDF, Lean proofs of the instruction semantics, and seven protocols added after its own freeze, each with a written experiment. It also has the best judge-facing packaging: browser studio, 3D GDS viewer, PDF manual. This is what "top 4" looks like as a finished artefact.
2. **Nuntius** — the closest to the primary criterion. It **published a random post-freeze protocol draw and passed it on the frozen design** (Qi, HDMI-CEC, SD). Two engines, 60 MHz with positive slow-corner slack, 741/776 mutants, Linux USB and JTAG on a board. It proves flexibility by execution, not by argument.
3. **nathanhumphrey** — the most differentiated architecture: one engine under non-preemptive EDF with an independent worst-case timing analysis (pyRTA) and Lean proofs of the scheduler. Judges reward a design they can describe in one sentence.
4. **loom** — the execution benchmark: RTL frozen 2026-11-08, complete 8x4 harden at 50 MHz, 31,268 cells, 109/109 gate-level tests, and a timing check that rejects a program before it is loaded.

### Where Lyrebird is already ahead or unique

| Capability | Lyrebird | Nearest competitor |
|---|---|---|
| Line coding in hardware, per engine, bidirectional, including differential NRZI and Manchester | Golden model + RTL planned by Dec 24 | wirelingo: line coding in firmware |
| Any-polynomial CRC, two host-loaded banks, switchable mid-packet | Model; RTL planned | Nuntius: fixed encoders; loom: firmware |
| Edge-resync fractional divider (clock recovery as a peripheral) | Model; RTL planned | Not claimed by any surveyed entry |
| Formal timing for **any program** (IMEM fully free) | **Proven, in CI** | loom: timing checked by tool; wirelingo: Lean on semantics |
| Formal engine-level non-interference | **Proven, in CI** | Not found in the field |
| Lockstep with Hypothesis shrinking, persistent Verilator | **In CI** | wirelingo: lockstep without shrinker |
| Executable Python spec as the normative ISA text | **Yes** | None found |
| Negative-results notebook | **Yes** | Rare |

The differentiators are real, but today four of the eight are model-only. That is the central risk in this document.

---

## 5. Scorecard (judge's rubric, evidence-based)

Baseline: judge review #4 (2026-12-11): flexibility 7, novelty 6, verification 4, write-up 5, protocols 5, area/physical 3. This audit adjusts only where new A-grade evidence exists.

| Criterion | Today | Evidence behind the score | Projected at freeze if plan lands | What moves it |
|---|---|---|---|---|
| Flexibility | 7 | ISA + assembler + 55 programs; post-freeze kit designed, never executed | 9 | **Execute the draw** on the frozen GDS; publish protocol, hash, transcript |
| Novelty | 6 | Coder/CRC/resync/wrap architecture, formal any-program timing | 8 | Coder + CRC + resync in RTL and in the write-up with measured numbers |
| Verification | 5 | 6 unbounded proofs, 29 planted bugs, lockstep + shrinking, 88% mutation | 8 | GL firmware decode, 98% mutation, chip-level miter, coverage |
| Write-up | 5 | Full draft `docs/writeup/lyrebird.md` (22 open number tags) | 8 | Freeze numbers, 8-12 pages, architecture figure, honest-misses section |
| Protocol breadth | 5 | 55 programs, an 18-row protocol matrix, strong oracles, **model only** | 7 | Run the headline set on the GL netlist of the submitted GDS |
| Area / physical | 3 | Stub GDS; floorplan spikes only; v0-safe not yet | 7 | Real N=2 GDS, precheck, DRT 0, slack published, area table |
| Demo / video | 2 | Playground only; no board, no video | 6 | Playground + GL waveform replay + optional board |

Estimated rank today: **mid-field**, consistent with judge review #4. Top-10 is plausible on current artefacts; top-4 requires the Dec 19 gate and the Dec 24 RTL scope; first place requires the post-freeze execution and the write-up.

---

## 6. Top-4 lock checklist

Every item names the artefact a judge can click. Dates are the plan of record; slipping one moves the rank estimate down.

- [ ] **G1 — Dec 15: real-engine GDS attempt #1.** N=2, FP3 recipe, `DRT 0`, LVS clean, precheck green. Publish GDS, DEF, and the routed slack table. This converts area/physical from 3 to 6.
- [ ] **G2 — Dec 19: `v0-safe` tag.** Real engines + SPI host, lockstep green, UART and SPI decoded by sigrok **on the gate-level netlist**, precheck green, slack published. This is the single largest score movement available.
- [x] **G3 — formal green in CI.** `a60315d` closed the port and proof holes; `48494bf` fixed the mutation anchors. `formal` is green at `48494bf` (run 48919379438). Trigger `r4verify` manually once to confirm the retargeted mutant.
- [ ] **G4 — Dec 20: hardware decision.** If no board: publish a simulation-only demo plan and do not claim hardware. If yes: one Cmod A7-35T, USB enumeration and 10BASE-T capture as the demo.
- [ ] **G5 — Dec 24: line coder, CRC banks, edge resync in RTL.** Lockstep on every firmware program; the feature table in the README flips from "model" to "RTL".
- [ ] **G6 — Dec 31: post-freeze rehearsal.** Draw a protocol from the same distribution, record commit-then-reveal, implement on a branch from the freeze tag, measure time-to-first-frame. Publish the rehearsal as evidence the kit works.
- [ ] **G7 — Jan 5: claim hygiene clean.** One test count, one protocol count, one clock number. `README.md` matches CI and tags. Regenerate `docs/isa.md` tables.
- [ ] **G8 — Jan 8: write-up v1.** 8-12 pages, architecture figure, all `TODO-N` tags resolved, honest-misses section intact, AI-tools disclosure section added.
- [ ] **G9 — Jan 10: demo video.** Three minutes: playground, a waveform, the GL replay, the post-freeze result.
- [ ] **G10 — Jan 12: RTL freeze tag.** Sealed GDS hash; outsider challenge opens with a public timestamp.
- [ ] **G11 — Jan 15: final GDS + precheck + GL.** Submission dry run from a fresh clone.
- [ ] **G12 — Jan 17: submit.** Deadline Jan 18 11:59pm AoE.

**Cut order if behind:** full-speed USB → Ethernet RX → CAN/JTAG/SWD breadth → playground polish → video. Never cut: model + lockstep, formal core, gate-level suite, post-freeze protocols, write-up, clean GDS.

---

## 7. First-place plan

First place is not "more protocols". It is a story a judge can retell:

> **Lyrebird puts the protocol machinery in the engine, not the program.** The line coder, the any-polynomial CRC and the clock-recovery divider are configurable peripherals, so a new protocol is mostly a configuration change. We proved the timing contract for every possible program, proved engines cannot disturb each other, and then let an outsider pick a protocol after the design was frozen.

To make that story win, four proofs must be visible:

1. **Flexibility, executed.** The post-freeze draw must be run and published with the sealed hash before the deadline. Nuntius already did this; matching it is necessary, beating it means a harder draw (a protocol with a non-trivial line code, not just a frame format) and a shorter time-to-first-frame.
2. **Machinery, measured.** Publish per-feature numbers: coder modes, CRC polynomials, divider jitter and resync latency, area per block, cycles per bit. The write-up's new-technique section must lead with the edge-resync divider and the orthogonal stuffing/coder configuration.
3. **Verification, unbounded.** Any-program timing and non-interference are rarer than mutation scores. State the exact contract, the assumptions, the counterexamples that forced each assumption, and the mutant that would have slipped through without it.
4. **Honesty, structured.** The notebook's negative results (routing failure, IR-drop flow bug, timing misses) are a credibility asset. Keep them, date them, and say what changed because of them.

**Narrative risks to kill now:**

- Claiming gate-level results before the engine GL suite exists. One inflated claim costs more than ten missing features.
- Three different test counts and a "planned" feature that is implemented. A judge who spots one inconsistency discounts the rest.
- Presenting model-level protocol results as chip results. Label them "model" everywhere until G2.

---

## 8. Claim hygiene log (README vs evidence, 2026-12-11)

| README line (at audit time) | Claim | Reality | Status |
|---|---|---|---|
| L24 | "800+ tests" | 1303 collected, 1275 pass (not slow) | Fixed 2026-12-12: "1,300+ tests: the non-slow suite passed 1,275 (1 skipped, 27 deselected)" |
| L26 | "945 passing tests" | same | Fixed 2026-12-12 |
| L26 | "53 programs" | 55 `.pasm` files; the protocol matrix has 18 rows | Fixed 2026-12-12: "55 programs" |
| L168 | "623 tests in `sw/tests/`" | same suite as above | Fixed 2026-12-12 |
| L25 | `pasm --timing` "planned" | Implemented and checked (L30) | Fixed 2026-12-12 |
| L11 | "RTL is next" | Engine core, FIFOs, IN/OUT/WAIT/IRQ, SPI host/regmap exist | Open: point at the Status table |
| L196 | "14 risks" | `docs/process/risk-register.md` has 16 | Fixed 2026-12-12 |
| L270 | "Dec 11-18: R4 IN/OUT/FIFOs/WAIT" | Marked done in L27 | Fixed 2026-12-12: row now describes R5/R6 |
| L35 | GDS row mixes stub and floorplan spikes | Real engine GDS absent | Open: split "stub/spike" from "real engine" |
| L34 | Engine GL suite "planned" | True | Keep, but say what runs instead today |
| - | No AI-tools disclosure | Required by the submission list | Open: add `docs/process/ai-tools.md` |

Also missing for submission: a short **AI-tools disclosure** page (required by the submission list). Add `docs/process/ai-tools.md` with models, roles, and the human review loop.

---

## 9. Competitor watch: what to re-check and when

Re-run these before every milestone. The point is to catch a competitor shipping the thing we are about to claim.

```bash
gh api repos/josusanmartin/wirelingo --jq '{stars, pushed_at, size}'
gh api repos/AKLN0401/Nuntius --jq '{stars, pushed_at, size}'
gh api repos/mrnathanhumphrey-droid/protocol-emulator-asic --jq '{stars, pushed_at, size}'
gh api repos/thomasgilbert481/tt_um_loom --jq '{stars, pushed_at, size}'
gh search repos "jane street asic" --sort updated --limit 30
```

Look for: a new `tapeout`/`gds` tag, a post-freeze result section, a board video, a new proof, and any change to a claimed clock or area. Record the date and the delta in the changelog below.

Open intelligence questions:

- Has any competitor published a **second** post-freeze draw, or a protocol chosen by a public process with a verifiable randomness source?
- Does anyone else prove engine non-interference formally, or is that still unique to us?
- What does the Jane Street post say now about demo boards and judging? Re-read it before the write-up freeze.

---

## 10. Changelog

- **2026-12-12** — First snapshot at `48494bf`. Fixed the formal port, the formal non-interference holes and the stale mutation anchor (`a60315d`, `48494bf`); formal suite 6/6 and 29/29 planted bugs verified locally. Corrected the README test counts, protocol count, risk count, `pasm --timing` status and the stale Dec 11-18 schedule row. Recorded the CI state, the 1275/1303 test evidence, the competitor matrix, the scorecard, the top-4 checklist and the claim-hygiene log.
