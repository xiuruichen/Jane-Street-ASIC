# Competitive audit and positioning (living document)

Status: **living**. First snapshot 2026-12-11 (local) / 2026-12-12 (UTC), commit `48494bf`; current snapshot `171c88f`.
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
| `origin/main` | `171c88f` | `git log --oneline -1` |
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
| CI at `171c88f` | `formal` **green** (2m2s); `test`, `docs`, `host`, `coder`, `site` green; `hw`/`gds` pending behind the concurrent `dual-wire` branch runs at audit time | Actions run 48920270303 |
| `r4verify` retarget check | Dispatched as run **48919814741** after the mutant fix; `lockstep-ci`, `mutants-all`, `mutants-random` were still running at audit time | Actions |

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

### Direct phrases from the official post (re-read 2026-12-11)

These settle several positioning arguments, so they are quoted rather than paraphrased:

- **Fewer protocols can win:** "A design with fewer protocols but a strong architecture and verification approach can definitely be competitive."
- **Hardware protocol machinery is explicitly rewarded:** "For USB and Ethernet, the more of the protocol work (line coding, CRC, clock recovery) your chip does itself, the better." This is the strongest official support for Lyrebird's coder, CRC and edge-resync divider. The field also has such blocks, so the claim must be about *orthogonal, per-engine configuration and measured results*, not existence.
- **Area use is a tiebreaker:** "each winner takes up a full 8x4 slot, so we'll favor designs that make the most of the area." A small but complete design is weaker than a full slot doing real work.
- **No clock target:** "There's no target. Pick one that closes timing after place-and-route." 60 MHz on the demo board is confirmed. I/O tops out around 66 MHz with about 10 ns pad round trip.
- **Concurrency is a plus, not required:** running protocols concurrently and supporting both controller and target roles help.
- **AI tools are expected:** "Yes. Please describe how you used them in your write-up." The disclosure is mandatory prose, not a footnote.

The submission form is still "to be published closer to the deadline" (as of this read); the sign-up form is not the submission. Watch the post for the final link.

---

## 3. Evidence ledger: what a judge can verify today

### A-grade (artefact in the repo or CI)

- 1303 collected tests; 1275 pass in the non-slow suite (`sw/`).
- Formal: six proof tasks on the real engine RTL, any-program timing and engine-level non-interference, re-run green at `a60315d`.
- Lockstep Verilator-vs-Python model with Hypothesis shrinking (`test/lockstep/`), in CI (`hw`, `host`, `coder`, `r4verify`).
- 55 firmware programs with independent oracles (sigrok decoders, Scapy, `crcmod`, peer models) — **on the chip model**.
- TT flow with IHP SRAM macros green in CI (`gds` workflow); 4-macro stub hardens and passes precheck and GL.
- Floorplan spikes: 2 engines + 3 macros route clean at 17.2 ns; 4 engine-sized blocks + 5 macros route clean but miss slow-corner setup by 1.48 ns at 20 ns. The FP4 hybrid (three real `engine.sv` instances at a realistic size, 3 IMEM + 1 DMEM, 16.67 ns) routes DRT 0 / LVS clean but has slow-corner setup **-1.734 ns**; N=2 is the only closed engine count. The named recovery path is slow-corner resizing plus a prefix adder for the JTAB add, with the A_DOUT pipeline as the fallback.
- Browser playground running the repo's own model and assembler in Pyodide; live site green.
- One-command judge replay (`scripts/judge_replay.sh`): generator freshness, UART demo on the model, key model tests, formal timing, and a lockstep build plus directed test, with labelled skips for missing tools. Fresh-worktree run at `23b71a0`: **7 passed, 0 failed, 1 labelled skip** (GDS/GL). GDS/GL remain CI-linked.

### B-grade (documented, test-backed, not re-run here)

- 29/29 planted formal bugs killed.
- Generated RTL mutant campaign: 1,043 of 1,184 valid mutants killed (88.1%) at the time of writing.
- USB low-speed EP0 enumeration against an independent host model, tolerant to ±5% clock error.
- 10BASE-T transmit with on-chip FCS, checked with Scapy.

### C-grade (claims without an artefact)

- "53 programs" (there are 55 `.pasm` files; the protocol matrix has 18 rows). Fixed 2026-12-12.
- Test-count claims in `README.md` were inconsistent: **800+**, **945**, and **623** appeared in different sections. Fixed 2026-12-12 to one dated number.
- `pasm --timing` was called "planned" in the Status table and "implemented and checked" two rows later (fixed 2026-12-12).
- README "What is different" implies the line coder, CRC and clock recovery are unique; the field has equivalent hardware (wirelingo Line Unit + CRC tap, Nuntius encoding table + bit timer, nathan clock recovery + symbol generator). The formal contract is the defensible differentiator.

### D-grade (plan or model only)

- Real-engine GDS, gate-level firmware runs, chip-level non-interference miter, `v0-safe` itself.
- Post-freeze outsider challenge: protocol and sealed-hash machinery exist; **no draw has been executed**.
- FPGA/board demo: none; hardware decision due Dec 20.

---

## 4. Competitor field (verified 2026-12-12, GitHub API + raw READMEs)

Stars are not judging, but they correlate with external scrutiny and post-freeze testing. Sizes are repository size, a rough proxy for docs and assets. Every row below was read from the repository, not from memory.

| Repo | Last push | Claimed design | Physical status | Verification | Flexibility evidence | Judge-facing |
|---|---|---|---|---|---|---|
| `jeddfadhley/protocol-emulator-asic` (Chronium) | 2026-12-12 | 3 engines, 512-word IMEM each, shared packet RAM + DMA, MAC, shared line decoder (NRZI/Manchester/unstuff), CRC | **Full 8x4 GDS**, precheck/DRC/LVS/antenna clean, template STA 66 MHz +0.617 ns, **50 MHz guaranteed** (+1.399 ns all corners) | **Pad-level whole-chip NI proof** (48/48 mutants fail), ISA conformance 15/15, eqy 2,813 points, lockstep 20M clocks, 282/300 mutants, SDF GL 178/178 at 50 MHz and 181/181 at 66 MHz | **67/68 blind sigrok decoders** written by fresh AI agents (50 protocols never programmed); 65/68 on RTL through SPI | FPGA: Mac enumerated a USB keyboard; audio codec, I2C and lwIP ping answered; browser playground, write-up site, `reproduce.sh` |
| `JessicaTemplet/td-ut-protocol-emulator` (TD-µT) | 2026-12-11 | dual engine, bit pipe (NRZI/stuffing/CRC-32), digital-PLL clock recovery, Manchester TX, **Shadow mode** | **Full 8x4 harden at 50 MHz**, DRC/LVS/antenna/precheck clean; post-layout cocotb 19/19 | eqy 304/304 partitions, unbounded FIFO and Shadow proofs, 63 injected faults, 48 Cyclesim suites, sigrok 7 protocols | No post-freeze draw; Shadow verifies a live device against the same program | 3 FPGA bitstreams (simulation-checked), MicroPython host, 29 KB write-up, one-command regression |
| `josusanmartin/wirelingo` | 2026-12-06 | 3 cores, 3×256×32 SRAM, 32-bit ISA | **Full 8x4 harden, 50 MHz all corners, 10/10 precheck, hosted CI reproduces the netlist bit for bit** | Lean 4 152 theorems, SymbiYosys, routed-netlist equivalence 10,754 pts, 419 mutants, GL/SDF | **7 experiments on frozen RTL/netlist (slow-corner SDF), incl. a fresh-context AI agent protocol (BMC-8)** | 3D GDS viewer, browser Studio with 1 ps VCD, PDF manual, one-command replay |
| `AKLN0401/Nuntius` | 2026-12-01 | 2 engines, per-lane encoding table + CRC + bit timer | 60 MHz, +1.096 ns slow, DRC/LVS clean; **official CI run still pending** | 586 model + 291 RTL tests, 741/776 mutants, netlist equivalence 551/552, 96.1% line coverage, GL/SDF | **Public drand draw (Qi, HDMI-CEC, SD) 3/3 on RTL + GL, sigrok-decoded** | `make demo` (9 protocols), 3D layout site, power table |
| `mrnathanhumphrey-droid/protocol-emulator-asic` | 2026-12-11 (branch `work/v2-final`) | 1 engine, non-preemptive EDF over 5 lanes, 19 opcodes, PIT inference tile | v1 6x4 50 MHz **closed**; v2 8x4 60 MHz harden in progress, last signoff −1.882 ns | 146 CI gates, 184 planted defects (178 named killers), pyRTA bound, Lean model + RTL replay, dual-simulator trace corpus | v1 FPGA bench witnesses (UART, I2C FRAM, DS18B20 1-Wire) re-checked in CI | One-command `ci/run_gates.sh`, full docs index |
| `Parthiv191/JS-ASIC` | 2026-12-11 | 2 engines, timed steps, FIFOs, clocked lanes, bus detector, capture log, **on-chip learning fuzzer** | Full 8x4 GDS at **40 MHz**, 60.5% utilisation, slow +4.09 ns, precheck/GL/GL co-sim | 89 bugs caught, formal (SPI, fetch, detector, FIFOs), mutation, cycle-exact co-sim | Role-switching programs (controller/target/monitor) from one description; fuzzer learns responses | Basys 3 FPGA layers 2–6; 11 protocols in every role |
| `kdp1965/ihp-um-janestreet-prism` (PRISM) | 2026-12-11 | TinyQV RISC-V SoC + 2-shard PRISM state machine, latch-array CFGMEM, per-shard CRC/FIFO/DMA, VGA/SPW/CAN chromas | **Full 8x4 GDS** on `main`, DRC/LVS/antenna 0, die 1.225 mm², 31,327 stdcells / 448,970 µm² (55% stdcell util); **64 MHz typical +0.230 ns, slow −6.784 ns (915 setup violations)** | cocotb chip-level programs, formal on TinyQV blocks, a 237 KB model suite, Arty A7-35T | 29 compiled protocols in `chromas/` (CAN, Ethernet, USB LS, VGA, SpaceWire…); FPGA prints hello, PRISM itself untested on board | 63 KB datasheet, interface doc, FPGA Ethernet host bridge |
| `2AMLogic/sg13cmos5l-protocol-emulator` | 2026-12-12 | tiny CPU, 256×16 IMEM, UART/SPI/I2C | **GDS/precheck/gl_test green at 50 MHz**, die 1.225 mm², 6.92% core occupancy | RTL benches, append-only evidence records, boot ROM, mutant checks | UART/SPI-flash boot loaders; USB/Ethernet explicitly not built | AI-use doc, architecture and verification docs, public tool issues |
| `WilliamZhang20/protocol-emulator` | 2026-12-11 | single engine, 2 real-time action lanes, atomic pin claims, LFSR/CRC, FIFOs | 6x4 at 50 MHz, `gds` in progress; lint/synth-check/GDS preflight green | cocotb smoke/UART/clocked/fuzz, formal SRAM/UART/FIFO/ownership/mutation | SPI/I2C/JTAG/LS-USB as action-region programs | Architecture/ISA/host docs |
| `devanandanj/protocol-emulator-asic` (PEmu) | 2026-12-11 | 16-opcode core, two FIFOs, 256-word SRAM | **GDS at 50 MHz**, 0 DRC/LVS/antenna | C++ model lockstep, 8 programs, independent CAN receiver, timing side-channel demo | 8 programs; no post-freeze test | Small, readable repo |
| `TheSiliconForge/SiliconForge-Protocol-Emulator` | 2026-12-11 | 4 engines, 20-bit ISA, line coding, CRC-5/16/32, DPLL | **`gds` CI failing** | SystemVerilog benches, Verilator lint | — | Datasheet and design rationale |
| `thomasgilbert481/tt_um_loom` | 2026-12-08 | 4 barrel threads, deadline timebase | **Complete 8x4 harden, 50 MHz, 31,268 cells** | GL 109/109, formal, timing check before load | — | Frozen 2026-11-08 |
| `smprather/janestreet-blog-serial-protocol-emulator` | 2026-11-16 | 1 CPU + SERDES, 10BASE-T RX/TX | — | 48 firmware tests, mutation | — | — |
| `pivotvlsi/jane_street_asic_protocol_emulator` | — | 10 cores (README), 256×16 SRAM each | — | Broad protocol claims | — | Debug controller |

Watchlist (lower activity or less complete, still worth a periodic look): `sjrai007/gp_pae` (Hardcaml lanes), `shadow30812/tt-pex-jsc`, `toshalkumbhar8979-design/Proteus` (`gds` cancelled), `OliverKlug/sophos-protocol-emulator`, `satyaammu93/jane-street-asic-2026` (Tempo), `pragyaangaur/Linecraft`, `LOVE4KIMCHAEWON/pinscript-asic`, `ColonelToad/janus`. Newly found and read for this snapshot: `TheSiliconForge/SiliconForge-Protocol-Emulator` (4 engines, `gds` CI failing), `devanandanj/protocol-emulator-asic` (PEmu, GDS at 50 MHz), `2AMLogic/sg13cmos5l-protocol-emulator` (full GDS, 3 protocols), `Parthiv191/JS-ASIC` (role switching, 40 MHz GDS), `JessicaTemplet/td-ut-protocol-emulator` (TD-µT, full GDS, Shadow mode), `jeddfadhley/protocol-emulator-asic` (Chronium, full GDS, 67/68 blind decoders), `kdp1965/ihp-um-janestreet-prism` (8x4 GDS, RISC-V + PRISM, slow corner fails) and `WilliamZhang20/protocol-emulator` (6x4, action lanes).

**Physical reality of the field.** A full 8x4 GDS is not, by itself, a top-4 signal. Published metrics show how many entries close only on the typical corner: Parthiv is a 40 MHz design with +4.09 ns slow; PRISM targets 64 MHz and meets it typical (+0.230 ns) but misses slow by **−6.784 ns with 915 violating paths**; nathan's v2 misses by −1.882 ns; even TD-µT's "50 MHz" comes from a template signoff. Chronium (+1.399 ns all corners at 50 MHz), wirelingo (50 MHz all corners) and Nuntius (60 MHz, +1.096 ns slow) are the exceptions. Our FP3 N=2 result (+0.03 ns slow at 60 MHz on re-time, +0.235 ns at 17.2 ns with the flow checker) is therefore a *strong* physical position if it is reproduced on the real engine — stronger than several 8x4 entries. The plan should claim 60 MHz only with the routed slow-corner table attached, and should not trade that closure away for a third engine.

### The top tier (re-read 2026-12-11/12)

1. **Chronium (`jeddfadhley`)** — the strongest flexibility case in the field, and the closest to the primary criterion. Three engines, full 8x4 GDS, 50 MHz guaranteed (66 MHz template STA, +0.617 ns; 50 MHz +1.399 ns over every corner), SDF gate level, eqy, 282/300 mutants, and a **pad-level whole-chip non-interference proof** with 48 of 48 broken proof versions failing. Its blind test is the headline: fresh AI agents wrote transmitters for protocols the chip never had, and sigrok accepted **49 of the 50 new ones, 67 of 68 overall**, with 65 of 68 also passing on the RTL through SPI. On an FPGA a Mac enumerated it as a USB keyboard. Caveats: the proof requires branches and waits not to depend on data (17 of 48 pin-driving programs qualify, only `uart_tx` proved end to end); gate level has no wire delays and no setup/hold checks; 60 MHz misses by 0.101 ns at 55% duty; no silicon.
2. **TD-µT (`JessicaTemplet`)** — the most novel verification idea: **Shadow mode**, where the same program releases its pads and checks every drive against a live wire, with 64 recorded mismatches per engine. Formally proved unbounded for every program, configuration and input. Dual engine, bit pipe with NRZI/stuffing/CRC-32, digital-PLL clock recovery, Manchester TX, full 8x4 harden at 50 MHz, post-layout cocotb 19/19, eqy 304/304 partitions, 63 injected faults, sigrok on 7 protocols, USB low-speed, 10BASE-T TX/RX and CAN. Caveats: no FPGA board run (bitstreams are simulation-checked), CAN is error-passive, no post-freeze draw.
3. **wirelingo** — the completeness benchmark, and the one to copy operationally. Three cores at 50 MHz on all corners with a full 8x4 harden; hosted CI reproduces the netlist and GDS hashes; 10/10 precheck; routed-netlist equivalence; Lean proofs of a manual ISA specification; seven post-freeze experiments on the frozen RTL **and** slow-corner SDF, including a protocol written by a fresh-context AI agent. Its judge-facing packaging (browser Studio, 3D viewer, manual, one-command replay) is a full tier above ours. Caveat for honesty: it is not fabricated either; its FPGA evidence is the earlier 2-core version.
4. **Nuntius** — the closest to the primary criterion before Chronium arrived. It **published a public random draw and passed it on the frozen design and gate-level netlist** (Qi, HDMI-CEC, SD), with sigrok decoding. Two engines, a loadable encoding table proved for seven codes, a hardware bit timer that tracks a sender's clock, 741/776 mutants, 60 MHz with positive slow-corner slack. Caveat: the 60 MHz/DRC numbers come from a local run of the TT flow; the official CI run is still pending.
5. **nathanhumphrey** — the most differentiated architecture and the best verification *method*: non-preemptive EDF over five lanes with a published pyRTA bound and Lean proofs of the scheduler, 146 gates, 184 planted defects with named killers, dual-simulator trace corpus, and bench witnesses against real parts re-checked by CI. v1 is closed at 50 MHz on 6x4; v2 (8x4, 60 MHz, PIT protocol inference) is mid-harden, so its top-4 case rests on finishing v2.
6. **Parthiv191/JS-ASIC** — role-switching is a real idea: one owner-labelled description runs as controller, target or monitor, and an on-chip learning fuzzer mutates messages. Full 8x4 GDS at 40 MHz (60.5% utilisation, +4.09 ns slow), precheck, GL and gate-level co-sim, 89 bugs, formal on SPI/fetch/detector/FIFOs, and a Basys 3 bring-up. Caveat: 40 MHz and no post-freeze result.
7. **2AMLogic** — the evidence-first AI-native entry: full GDS/precheck/gl_test at 50 MHz, an append-only verification record per claim, boot ROM with UART and SPI-flash loaders, and a public AI-use document. Caveat: only UART/SPI/I2C are built, USB/Ethernet are not, and the core occupies 6.92% of the die, which works against the "make the most of the area" preference.
8. **loom** — the execution benchmark: RTL frozen 2026-11-08, complete 8x4 harden at 50 MHz, 31,268 cells, 109/109 gate-level tests, and a timing check that rejects a program before it is loaded.

### Where Lyrebird actually leads, and where it does not

The honest version matters more than the flattering one: several "unique" claims in our README are not unique in this field.

| Capability | Lyrebird today | Field comparison | Verdict |
|---|---|---|---|
| Per-engine line coding, bidirectional, differential, stuffing orthogonal | Model + RTL blocks | wirelingo: Line Unit on Core 0 with a fixed selectable menu; Nuntius: **loadable encoding table, 7 codes proved**; TD-µT: bit pipe with NRZI/stuffing/Manchester; Chronium: shared line decoder (NRZI/Manchester/unstuff); nathan: per-lane clock recovery + symbol generator | **Behind** in proof and integration; our mode set is broader but unproven |
| Any-polynomial CRC, two banks, mid-packet switch | Model + RTL block | wirelingo: 1..32-bit hardware CRC tap; Nuntius: CRC unit; TD-µT: CRC up to 32; Chronium: CRC per engine; nathan: CRC16 + polynomial solver | **Not unique**; our two-bank switch is a small edge |
| Edge-resync fractional divider | Model + RTL block | wirelingo: CDR in the Line Unit; Nuntius: bit timer that follows a sender; TD-µT: digital-PLL clock recovery + link health; nathan: clock recovery on lanes 1-4 at ±5% | **Not unique** |
| Formal timing for **any program** on the RTL, and engine non-interference | **Proven unbounded, in CI** | Chronium: **pad-level whole-chip NI proof** (data-independent programs) + ISA conformance; TD-µT: unbounded Shadow + FIFO proofs + eqy; wirelingo: Lean on a manual ISA spec; nathan: Lean model replayed against RTL | **Narrow lead** on the any-program retire contract; **behind** Chronium on pad-level NI |
| Lockstep with Hypothesis shrinking | **In CI** | wirelingo: lockstep + 419 mutants; Nuntius: lockstep; Chronium: 20M random clocks; nathan: two simulators + 184 defects; TD-µT: 48 Cyclesim suites | **Comparable**, not unique |
| Executable Python spec as the normative ISA text | **Yes** | none found with a normative executable spec | **Leads** (small) |
| DMEM TDM rings, chaining, hardware wrap | Model + RTL blocks | wirelingo: joinable FIFOs + virtual pins + flags; TD-µT: inter-engine FIFO + Shadow; nathan: lane flags + slot buffers | **Different, unproven** |
| Post-freeze challenge executed | **No** | Chronium: **67/68 blind sigrok decoders, 50 never programmed**; wirelingo: 7; Nuntius: 3/3 public draw; nathan: fresh-context agent + PIT | **Behind badly** |
| One-command judge replay | **Partial**: model demo, key model tests, formal timing and a lockstep sample in `scripts/judge_replay.sh`; no GL/GDS step yet | Chronium: `reproduce.sh`; TD-µT: `run_regression.sh`; wirelingo: `docs/judge/replay.py`; nathan: `ci/run_gates.sh`; Nuntius: `make demo` | **Behind on GL** |
| Board / real-device evidence | **None** | Chronium: Mac USB keyboard, audio codec, I2C, lwIP ping on FPGA; Nuntius: Linux USB + OpenOCD JTAG; nathan: UART/I2C FRAM/DS18B20; Parthiv: Basys 3; wirelingo: 2-core FPGA USB | **Behind** |
| UX: browser IDE, 3D GDS, manual | Playground only | wirelingo: full Studio + 3D + PDF; Chronium: playground + write-up/results site; Nuntius: 3D layout; TD-µT: 29 KB write-up | **Behind** |

The realistic conclusion: **our ideas are competitive; our evidence is not yet.** The chip is not differentiated by having a coder, a CRC or clock recovery — the field has those. It is differentiated by the formal contract on the real RTL and by the specific way those blocks are exposed as orthogonal, per-engine configuration. Both must be visible in RTL, in numbers, and in the write-up, or the novelty score stays at 6. Even then, Chronium's pad-level proof and blind-decoder run, TD-µT's Shadow mode, and wirelingo's Lean + seven experiments mean the formal contract alone no longer wins; it has to be paired with an executed flexibility result on the submitted netlist.

The central risk in this document is not that a competitor is smarter. It is that the submission arrives with the architecture in the model and the physical evidence behind schedule. **Every serious top-4 competitor has a complete harden, and five of them have either a blind/post-freeze execution, a whole-chip pad-level proof or both; we have neither.**

---

## 5. Scorecard (judge's rubric, evidence-based)

Baseline: judge review #4 (2026-12-11): flexibility 7, novelty 6, verification 4, write-up 5, protocols 5, area/physical 3. This audit adjusts only where new A-grade evidence exists.

| Criterion | Today | Evidence behind the score | Projected at freeze if plan lands | What moves it |
|---|---|---|---|---|
| Flexibility | 7 | ISA + assembler + 55 programs; post-freeze kit designed, never executed | 9 | **Execute the draw** on the frozen GDS; publish protocol, hash, transcript |
| Novelty | 6 | RTL-level any-program timing + non-interference proofs; orthogonal per-engine coder/CRC config; wrap/JTAB; DMEM rings | 8 | Put coder + CRC + resync in RTL, measure them, and lead the write-up with the formal contract (not with the blocks, which the field also has) |
| Verification | 5 | 6 unbounded proofs, 29 planted bugs, lockstep + shrinking, 88% mutation | 8 | GL firmware decode, 98% mutation, chip-level miter, coverage |
| Write-up | 5 | Full draft `docs/writeup/lyrebird.md` (22 open number tags) | 8 | Freeze numbers, 8-12 pages, architecture figure, honest-misses section |
| Protocol breadth | 5 | 55 programs, an 18-row protocol matrix, strong oracles, **model only** | 7 | Run the headline set on the GL netlist of the submitted GDS |
| Area / physical | 3 | Stub GDS; floorplan spikes only; v0-safe not yet | 7 | Real N=2 GDS, precheck, DRT 0, slack published, area table |
| Demo / video | 2 | Playground only; no board, no video | 6 | Playground + GL waveform replay + optional board |

Estimated rank today: **mid-field**, consistent with judge review #4 and with the field read in section 4. Top-10 is plausible on current artefacts. **Top-4 now requires the Dec 19 gate, the Dec 24 RTL scope, a completed harden, a gate-level firmware run, an executed post-freeze/blind result, and the formal headline in the write-up.** Eight entries already clear the physical bar; five also have a blind/post-freeze execution or whole-chip proof. First place additionally requires beating Chronium's 67/68 on an outsider-chosen protocol and making the formal contract the reason a judge believes the result, not a decoration.

---

## 6. Top-4 lock checklist

Every item names the artefact a judge can click. Dates are the plan of record; slipping one moves the rank estimate down.

- [ ] **G1 — Dec 15: real-engine GDS attempt #1.** N=2, FP3 recipe, `DRT 0`, LVS clean, precheck green. Publish GDS, DEF, and the routed slack table. This converts area/physical from 3 to 6.
- [ ] **G2 — Dec 19: `v0-safe` tag.** Real engines + SPI host, lockstep green, UART and SPI decoded by sigrok **on the gate-level netlist**, precheck green, slack published. This is the single largest score movement available.
- [x] **G3 — formal green in CI.** `a60315d` closed the port and proof holes; `48494bf` fixed the mutation anchors. `formal` is green at `48494bf` (run 48919379438). Trigger `r4verify` manually once to confirm the retargeted mutant.
- [ ] **G4 — Dec 20: hardware decision.** If no board: publish a simulation-only demo plan and do not claim hardware. If yes: one Cmod A7-35T, USB enumeration and 10BASE-T capture as the demo.
- [ ] **G5 — Dec 24: line coder, CRC banks, edge resync in RTL.** Lockstep on every firmware program; the feature table in the README flips from "model" to "RTL".
- [ ] **G6 — Dec 31: post-freeze rehearsal.** Draw a protocol from the same distribution, record commit-then-reveal, implement on a branch from the freeze tag, measure time-to-first-frame. Publish the rehearsal as evidence the kit works.
- [ ] **G7 - Jan 5: judge replay and claim hygiene.** `scripts/judge_replay.sh` now runs the model demo, key model tests, formal timing and a lockstep sample (2026-12-12). Add the GL waveform step after `v0-safe`/G2. One test count, one protocol count, one clock number. `README.md` matches CI and tags. Regenerate `docs/isa.md` tables.
- [ ] **G8 - Jan 8: write-up v1.** 8-12 pages, architecture figure, all `TODO-N` tags resolved, honest-misses section intact. The required AI-tools disclosure is already at [`docs/process/ai-tools.md`](../process/ai-tools.md); link it from the write-up.
- [ ] **G9 — Jan 10: demo video.** Three minutes: playground, a waveform, the GL replay, the post-freeze result.
- [ ] **G10 — Jan 12: RTL freeze tag.** Sealed GDS hash; outsider challenge opens with a public timestamp.
- [ ] **G11 — Jan 15: final GDS + precheck + GL.** Submission dry run from a fresh clone.
- [ ] **G12 — Jan 17: submit.** Deadline Jan 18 11:59pm AoE.

**Cut order if behind:** full-speed USB → Ethernet RX → CAN/JTAG/SWD breadth → playground polish → video. Never cut: model + lockstep, formal core, gate-level suite, post-freeze protocols, write-up, clean GDS.

### Gap to top-4, measured 2026-12-12

| Missing artefact | Who already has it | Cheapest close |
|---|---|---|
| Real-engine GDS + precheck | every top-tier entry | G1, then G2 |
| Gate-level firmware decode | Chronium, TD-µT, Nuntius, wirelingo, Parthiv, loom | G2 |
| Executed blind/post-freeze result | Chronium (67/68), Nuntius (3/3 draw), wirelingo (7) | G6 rehearsal, then G10/G11 |
| Whole-chip pad-level non-interference | Chronium only | Not planned; the chip-level miter is a weaker claim. Do **not** claim parity. |
| Board or real-device witness | Chronium, Nuntius, nathan, Parthiv, wirelingo | G4 decision |
| Judge-facing manual/3D/replay | wirelingo, Chronium, Nuntius, TD-µT | G7, G9 |

The first two rows are the ones that decide top-4. The bottom row decides whether a judge notices.

---

## 7. First-place plan

First place is not "more protocols". It is a story a judge can retell:

> **Lyrebird makes the protocol machinery a configuration, and proves the timing before silicon.** The line coder, CRC banks and clock-recovery divider are orthogonal, per-engine configuration, so a new protocol is mostly a config change. We proved the retire contract for every possible program and proved engines cannot disturb each other. Then an outsider picked a protocol after the design was frozen, and it ran on the submitted netlist.

The field already has coders, CRCs and clock recovery (section 4), and it now has pad-level non-interference (Chronium) and Shadow verification (TD-µT). What it still lacks is an RTL-level **any-program retire contract** tied to an orthogonal per-engine configuration model, demonstrated on a completed chip. That combination is the headline to build the write-up around; the blocks alone are table stakes.

To make that story win, five proofs must be visible:

1. **Flexibility, executed.** The post-freeze draw must be run and published with the sealed hash before the deadline. Nuntius and wirelingo already did this; Chronium's 67/68 blind sigrok run sets the current bar. Matching them is necessary. Beating them means a harder draw (a protocol with a non-trivial line code, not just a frame format), run on the **gate-level netlist of the submitted GDS**, with a short, published time-to-first-frame.
2. **Machinery, measured.** Publish per-feature numbers: coder modes, CRC polynomials, divider jitter and resync latency, area per block, cycles per bit. Lead with the orthogonal stuffing/coder configuration and the two-bank CRC switch, not with the mere existence of the blocks.
3. **Verification, unbounded.** State the exact contract, the assumptions, the counterexamples that forced each assumption, and the mutant that would have slipped through without it. This is where we can beat wirelingo's Lean-on-a-manual-spec: ours is on the RTL.
4. **Reproducible in one command.** A judge must be able to run a short replay without reading a plan. `scripts/judge_replay.sh` now covers the model, the formal timing proof and a lockstep sample; it must gain the gate-level waveform step once the real GDS exists. Chronium, wirelingo, TD-µT and nathan already have the full version.
5. **Honesty, structured.** The notebook's negative results (routing failure, IR-drop flow bug, timing misses) are a credibility asset. Keep them, date them, and say what changed because of them.

**What first place also needs, and we do not control:** Chronium's proof condition leaving data-dependent timing out of scope, its 50 MHz guarantee holding, wirelingo not fabricating, Nuntius' official CI staying green or failing, nathan's v2 not closing, TD-µT having no board run, Parthiv staying at 40 MHz. We cannot plan on those. The controllable path is to be the only entry with a *formal, RTL-level any-program reprogrammability argument* backed by a *completed* chip and an *executed* outsider draw on the submitted netlist.

**Narrative risks to kill now:**

- Claiming gate-level results before the engine GL suite exists. One inflated claim costs more than ten missing features.
- Three different test counts and a "planned" feature that is implemented. A judge who spots one inconsistency discounts the rest.
- Presenting model-level protocol results as chip results. Label them "model" everywhere until G2.
- Claiming "unique" hardware that wirelingo, Nuntius and nathan also have. The write-up must claim only the formal contract and the orthogonal configuration, with numbers.

---

## 8. Claim hygiene log (README vs evidence, 2026-12-11)

| README line (at audit time) | Claim | Reality | Status |
|---|---|---|---|
| L24 | "800+ tests" | 1303 collected, 1275 pass (not slow) | Fixed 2026-12-12: "1,300+ tests: the non-slow suite passed 1,275 (1 skipped, 27 deselected)" |
| L26 | "945 passing tests" | same | Fixed 2026-12-12 |
| L26 | "53 programs" | 55 `.pasm` files; the protocol matrix has 18 rows | Fixed 2026-12-12: "55 programs" |
| L258 | "125 or more (53 today)" | 55 `.pasm` files | Fixed 2026-12-12: "(55 today)" |
| L168 | "623 tests in `sw/tests/`" | same suite as above | Fixed 2026-12-12 |
| L25 | `pasm --timing` "planned" | Implemented and checked (L30) | Fixed 2026-12-12 |
| L11 | "RTL is next" | Engine core, FIFOs, IN/OUT/WAIT/IRQ, SPI host/regmap exist | Fixed 2026-12-12 |
| L196 | "14 risks" | `docs/process/risk-register.md` has 16 | Fixed 2026-12-12 |
| L270 | "Dec 11-18: R4 IN/OUT/FIFOs/WAIT" | Marked done in L27 | Fixed 2026-12-12: row now describes R5/R6 |
| L35 | GDS row mixes stub and floorplan spikes | Real engine GDS absent | Acceptable: the text separates stub from spike; real-engine GDS still absent (G1) |
| L34 | Engine GL suite "planned" | True | Keep, but say what runs instead today |
| - | No AI-tools disclosure | Required by the submission list | Fixed 2026-12-12: `docs/process/ai-tools.md` |

The claim fixes, the AI-tools disclosure and the first version of the judge replay are done. Remaining before submission: the real-engine GDS (`v0-safe`), the engine gate-level suite, and the GL step of the replay.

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

- **2026-12-12 (second pass)** — Re-read the official post after the first snapshot: still no submission form; confirmed the FAQ's added constraints (custom SDC via `PNR_SDC_FILE`/`SIGNOFF_SDC_FILE`, all VPWR/VGND shapes connected in the IR-drop report, 60 MHz demo clock with no fractional division). Added PRISM and WilliamZhang20 to the matrix and a "physical reality" paragraph: several 8x4 entries close only on typical, and our N=2 60 MHz recipe may be a stronger claim than their area. Re-ranked the field count: eight complete hardens, five with blind/post-freeze or whole-chip proof.
- **2026-12-12** — First snapshot at `48494bf`. Fixed the formal port, the formal non-interference holes and the stale mutation anchor (`a60315d`, `48494bf`); formal suite 6/6 and 29/29 planted bugs verified locally. Corrected the README test counts, protocol count, risk count, `pasm --timing` status and the stale Dec 11-18 schedule row. Re-read wirelingo (2026-12-06), Nuntius (2026-12-01) and nathanhumphrey (2026-12-11) at source level: corrected the competitor matrix, withdrew three "unique" claims that the field also has, and reframed the first-place case around the RTL-level formal contract plus one-command replay. Added the required AI-tools disclosure (`docs/process/ai-tools.md`), fixed the "RTL is next" line and retitled `docs/isa.md` to v1.2 to match its contents. Re-read the official competition post and quoted its explicit statements: fewer protocols with a strong architecture can win, hardware line coding/CRC/clock recovery is rewarded, and area use is a tiebreaker. Added `scripts/judge_replay.sh` and `docs/judge-replay.md`: one command runs the generator check, a UART model demo, key model tests, the formal timing proof, and a lockstep build plus directed test, with explicit labelled skips for GDS and gate level. GitHub search found six entries absent from the first matrix; read all six at source level. **Chronium (`jeddfadhley`) is the new pace-setter**: full GDS, pad-level whole-chip non-interference proof, 67/68 blind sigrok decoders. **TD-µT (`JessicaTemplet`) adds Shadow mode** with an unbounded proof and full harden. Parthiv191 (role switching, 40 MHz GDS), 2AMLogic (full GDS, 3 protocols), PEmu (GDS at 50 MHz) and SiliconForge (`gds` failing) are also now in the matrix. The top-4 bar and first-place plan were rewritten around these results.
