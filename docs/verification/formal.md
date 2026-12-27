# Formal verification

Tools: SymbiYosys (sby) with oss-cad-suite 2026-12-09 (Yosys 0.71, yosys-slang plugin for `bind` and hierarchical
references). Run everything with `formal/run.sh` after `. scripts/env.sh`. `rtl/` is not touched: checkers attach with
`bind engine ...` (`formal/f_timing.sv`) or wrap two copies of the engine (`formal/f_pair.sv`) or of the chip (`formal/f_chip_ni.sv`).

## Properties

Every proof below is unbounded (an inductive invariant closes). "k" is the induction depth; the base case covers k steps from an arbitrary power-up state. Times are local, one solver at a time.

| Property | File | Engine | Depth / status | Time |
|---|---|---|---|---|
| T1 invariant `ticks + delay_left_q == d_exp`, `ticks <= d_exp` | f_timing.sv | abc pdr | unbounded | 4 s (whole task) |
| T2 an execute happens exactly on the (1 + delay)-th go tick after the last completion; no go tick means no execute | f_timing.sv | abc pdr | unbounded | (same) |
| T3 a stalled execute completes nothing, leaves delay_left at 0 and holds pc | f_timing.sv | abc pdr | unbounded | (same) |
| I1 no stale instruction: whenever a tick is allowed, the instruction register holds the word that program memory holds at pc, after any jump, wrap, restart, reset, injected word or host write | f_fetch.sv | smtbmc yices | k-induction, unbounded | 1 s |
| I2 an injected word stays in the instruction register, unchanged, until it has run | f_fetch.sv | smtbmc yices | k-induction, unbounded | (same) |
| I3 exact refetch cost: ticks are blocked for 2 clks after a reset or a program write and for 1 clk after a restart or a tick, and never otherwise | f_fetch.sv | smtbmc yices | k-induction, unbounded | (same) |
| C1-C3 FIFO (tx and rx): count in range and equal to an independent queue model, flags and pointers consistent with count, head word is the oldest accepted push | f_fifo.sv | abc pdr | unbounded | ~6 s |
| C4-C6 engine FIFO rules: no RX push when full (unless host pops), no TX pop when empty (unless host pushes), `overflow` sticky and set only by a refused non-blocking PUSH, non-blocking PULL on empty copies X, count 0 | f_fifo.sv | abc pdr | unbounded | (same) |
| E1 one clk after any `clear`, every listed flop (`F_STATE_EQ`), the live FIFO words and the pin/PC outputs are equal in two copies with independent arbitrary state and identical inputs | f_pair.sv `F_RESET` | smtbmc yices | 1-induction, unbounded | 3 s |
| N1 engine-level non-interference: same program, pins and host traffic; `irq_in`, DMEM read data that is not valid and the chain data of an idle chain port and the register write data without a write differ arbitrarily; from the first clear on, all state (`F_STATE_EQ`, FIFO words, pointer consistency) and every output (pins, chip pins, PC trace, cfg read data, FIFO flags, host rx data, irq pulses, DMEM request) stay equal | f_pair.sv `F_NI` | smtbmc bitwuzla | 1-induction, unbounded | 11 s |
| N2 chip-level isolation, for engine 0 and for engine 1: every input of the engine except `irq_in`, and every pin the other engine does not drive, is independent of the other engine | f_chip_ni.sv, chip_ni.sby `k0`, `k1` | smtbmc bitwuzla | 1-induction, unbounded | 29 s each |
| Lemma for N2: tail = head + count (modulo ring size) for every ring | f_chip_ni.sv `F_PTR`, chip_ni.sby `ptr` | smtbmc bitwuzla | 1-induction, unbounded | 23 s |
| N3 whole-chip isolation with both real engines, for engine 0 and for engine 1: the engine's state, queues, rings and program memory, and every pin the other engine does not drive, are independent of the other engine. The step that joins engine and chip is part of the proof | f_join.sv, chip_join.sby `k0`, `k1` | smtbmc bitwuzla | 1-induction, unbounded | 90 s each (CI) |
| Ring bound: base + size of every ring stays within the 512-word memory, in every reachable state | f_ring_bound.sv | abc pdr | unbounded | |
| Premise of the ring bound: the SPI host never writes two registers on adjacent clks, for any pin activity | f_wr_spacing.sv | abc pdr | unbounded | |
| Ring registers change only on the clk after their set pulse; a chain never targets its own engine | f_ring_set.sv | abc pdr | unbounded | |
| A host request to the rings always names an existing engine, also when the SPI frame does not | f_host_e.sv | abc pdr | unbounded | |
| No CRC width outside 1 to 32 reaches the CRC unit | f_crc_width.sv | abc pdr | unbounded | |
| Memory ring rewrite: the area-optimised rings equal the original ones at their outputs (42 proofs, 10 of them controls that must fail) | dmem_eq/ | see `dmem_eq/run_obs.py` | see script | ~8 min |
| Vacuity covers (stall, max delay, delay countdown, FIFO full/empty/push+pop, overflow, pull empty/non-empty, pins driven in the miters) | all | smtbmc | reached (steps 2-3) | ~10 s |

Assumptions (all of them):
- N1: the program does not read the shared IRQ flags: no `IRQ` op, no `WAIT IRQ`, no `JMP IRQ_SET`, in IMEM word or EXEC word (`reads_irq` assume in f_pair.sv). This is the premise of the non-interference claim (an engine that reads IRQ flags is allowed to depend on them) and is stated in docs/isa.md.
- E1 and N1: `clear` is the engine's already-synchronized reset and lasts 1 clk. The 2-flop reset sync and the 3-clk chip budget are not covered (chip level).
- IMEM is a fresh arbitrary word every clk (`imem_q` free), a superset of every program; no coherence assumption. I1 to I3 are the exception: they model the memory at one address that the solver chooses, which stands for every address.
- Congruence lemma `F_CONGR` (f_state_eq.svh): for each combinational leaf module (shifter, rot16, ks_adder, pin_spread x2), equal inputs give equal outputs. This is a tautology for any combinational module, so it restricts no behaviour; it only gives the solver the lemma it needs to avoid bit-blasting two identical shifters. Its validity depends on those four modules being purely combinational, which `formal/check_leaves.sh` enforces in CI (fails on any `always_ff`, latch, `posedge`/`negedge`, `mem` in them). Covers confirm the assumptions do not make the miters vacuous.
- N1: the host configuration ports carry only values that the register block lets through (CRC widths in range, coder bits 3:2 zero), and a line coder rebuild never meets pending CRC bits. The CRC width part is proven in `f_crc_width.sv`. The rest follows from the register block and the length of an SPI frame, and is not proven.
- N2, rules for the user: the table under [Isolation between the engines](#isolation-between-the-engines). The rule on IRQ flags belongs to N1.
- N2, proven elsewhere: K's outputs are equal in the two copies while its inputs are (N1); base + size of every ring is at most 512 (`f_ring_bound.sv`); the ring pointer lemma (task `ptr`).
- N2, by induction over time: the memory is one symbolic word, so a read of a *different* word that waits in K's rings is assumed to return equal data. The same proof with that word's address shows that it was equal when it was stored, on an earlier clk.
- N2 and N3: the reset lasts at least 3 clks, as the datasheet asks.
- N3, rules for the user: the same table. The rules apply from the first clock after reset; the power-up state before that is arbitrary and different in the two copies, with one exception, premise M: when reset takes hold, K's program memory and its output register hold the same garbage in both. A program that jumps to words the host never loaded is therefore outside the claim.
- N3, proven elsewhere: base + size of every ring is at most 512 (`f_ring_bound.sv`). The CRC widths, the ring pointer lemma and the equality of K's outputs are assumptions in N1 and N2; in N3 they are part of the proof.
- N3, by induction over time: the two memory claims are asserted at one constant address that the solver chooses, which proves them for every address. The proof then uses them, for the previous clock only, at the address that was read.
- Unimplemented ops/conds are NOPs in the RTL and are proven as such (the sim-only `unimpl_q` is not part of the proofs).

Not proved here (bounded or out of scope):
- Functional correctness of IN/OUT/WAIT/IRQ against the Python model (polarity, thresholds, shifter results): covered by Verilator lockstep and Hypothesis, not by formal. The formal side proves only the FIFO rules, timing contract, reset completeness and non-interference for these ops.
- A flop missing from `F_STATE_EQ` is caught by N1's induction step if it is observable, and by E1 only if listed. Flops that exist in simulation only (`armed_q`, `unimpl_q`, `LYREBIRD_SIM`) are not synthesized in the formal view.

Notes.
- Root cause of the former red CI: the k-induction (depth 3) of the reset miter asserted state equality at every clk after the first clear, so the step required yices to prove two identical 32-bit shifters, adders and pin spreaders equal from independent flop variables (SMT bit-blasting of identical wide shifters, no structural sharing); R4's wider ALU/IN/OUT datapath made that exceed 15 min. Fix: E1 became a 1-step property keyed on the previous clk being a clear (no history needed); N1 got the congruence lemmas above and runs as plain 1-induction.
- Strengthening invariant: T1 for timing; for N1 the full-state equality `F_STATE_EQ` plus FIFO pointer consistency (also proven alone as C2).
- Simulation evidence for reset: the lockstep process builds Verilator with `--x-initial unique` and randomizes every flop before reset.

## Isolation between the engines

**Claim.** Take any two runs of the chip. The host sends the same frames on the same clocks, and all other input pins are equal. The data words that the host addresses to engine J may differ in every bit: its program, its registers, injected instructions and pushed data. So J may run a different program and behave in any way. Then the pins of the other engine, K, are equal on every clock.

**Rules.** The claim holds when all of these are true. Each rule excludes a path that exists on purpose.

| Rule | Why |
|---|---|
| K's program does not use the shared IRQ flags | The flags exist so that engines can signal each other |
| J does not drive K's pins, nor P13 to P15, and K does not read a bidirectional pin that J drives | An engine reads back the output pins, and a pin that J drives is an input pin that differs between the runs |
| The engines' rings do not overlap, and neither engine's output ring is chained to the other (`RX_DEST` = 15) | Chaining sends data from one engine to the other |
| The host sends no `RX_POP` frames for J. When it pushes data to J, J's output ring is on in both runs or in neither | How a pop proceeds depends on J's data. A push takes a place in the shared host queue only if the ring is on |

**Theorem** (N3, `chip_join.sby`; machine-checked for K = engine 0 and for K = engine 1). Take two copies of the unmodified `rtl/lyrebird_chip.sv`, each with both real engines and simulation models of the SRAM macros. Both get the same input pins, except for the SPI data bits of program, register, `EXEC` and push frames addressed to J, which are free. J's program memory returns any word on every clock, separately in each copy, so J runs any program, even one that changes itself. Then, on every clock after reset, these are equal in the two copies: K's state, its queues, its ring data, its program memory, and every engine pin at the chip's outputs (P0 to P7 and P13 to P15) that J does not drive. MISO and the interrupt output belong to the whole chip and are not part of the claim.

The theorem has these premises. P0 to P3 are the rules above.

| Premise | Content | Where it is proven |
|---|---|---|
| P0 | K does not execute an instruction that reads the shared IRQ flags, from its program or from `EXEC` | Rule for the user, not proven |
| P1 | `RX_DEST` is 15 for both engines, and J's rings do not overlap K's | Rule for the user, not proven |
| P2 | J does not drive K's pins or P13 to P15 | Rule for the user, not proven |
| P3 | No `RX_POP` frames for J. When the host pushes data to J, J's output ring is on in both copies or in neither | Rule for the user, not proven |
| M | K's program memory and its output register hold the same power-up garbage in both copies | Restriction of the claim, not proven |
| Reset | Reset lasts at least 3 clocks | Datasheet rule, not proven |
| Inputs | The host's frames have the same timing, commands and addresses in both copies, and all other input pins are equal. A bidirectional pin that J drives is such an input, so K must not read it | Part of the claim, and a rule for the user |
| Ring bound | Base + size of every ring is at most 512 | `ring_bound.sby` |

The step that joins engine and chip is now machine-checked. Two small steps remain outside the solver:

- The memory claims are proven at one arbitrary address. The proof uses them at every address, for the previous clock. This is an induction over time (see the assumptions above).
- The ring bound is proven on its own in `ring_bound.sby` and assumed here.

Nothing rests on simulation. The proof covers the RTL with the SRAM simulation models. A separate proof shows that the final netlist equals the RTL for any SRAM contents, once reset has lasted three clocks and while `RX_DEST` names no missing engine ([`formal/lec`](../../formal/lec/README.md)). P1 and the reset premise already require both, so the result carries over to the logic of the netlist.

**Older proof in two halves.** It stays in CI as a second, separate check. *Engine* (N1, `ni.sby`): two copies of the real engine with equal inputs have equal state and outputs, while `irq_in` may differ. *Chip* (N2, `chip_ni.sby`): the same two copies of the chip, but both engines are replaced by a module that has the ports of the real one and no logic (`engine_abs.sv`, generated from `rtl/engine.sv`; CI fails if the two differ). The solver chooses its outputs freely. K's outputs are assumed equal and J's are not. The proof shows that K's inputs, the writes to K's instruction memory and the pins that J does not drive are equal. The step from these halves to the claim was a paper argument. N3 replaces it.

**Not covered:** `WRITE_DMEM` frames with different data, and frames of a different length or at a different time. The two engines share one SPI port, so a longer load for J delays the next frame for K.

**Checks on the proof itself.** Results for N3 are from [run 51691617926](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51691617926) of the `formal-join` workflow (commit b849e52, 20 jobs, logs as artifacts). The `formal` workflow repeats the proofs, the replay and the leaks ([run 51691617732](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51691617732)).

- *Not vacuous.* The solver reaches all six cover points. Among them: ring data lands for K, the host pushes data for K, two different programs are loaded into J, and J's words on the memory's read bus differ between the copies while K runs. These covers start in any state that meets the invariants, not at reset. So `formal/join_sim/run.sh` also replays a real host session through the same testbench from reset, with random power-up state. K plays I2S audio from its ring while J is loaded and runs a UART in one copy and a servo pulse in the other. Then both engines drain full rings. Six runs of 257,482 clocks check every premise and every assertion on every clock. None is violated, and all six cover points are hit for each K.
- *Free inputs stay free.* In N2, the run fails if the count of free signals is lower than expected, so a tool that ties the engine outputs to a constant is noticed.
- *The premises are needed.* P0, P1, P2, P3 and M were removed one at a time (for K = engine 0), and the proof failed each time. Without P0, K's state differs. Without P1, the ring reads of K differ. Without P2, the pins differ. Without P3, the state of the shared host queue differs. Without M, K's program memory differs.
- *Leaks are caught.* `python3 formal/mutate.py --join` plants 11 leaks in the whole chip, one at a time, and the proof fails for all 11: the seven under N2 below, two that let the IRQ flags into K (N-irq-leaks-into-jmp, N-irq-leaks-into-osr), and two that carry J's memory words to K (J-read-bus-leaks-into-pins, J-ring-word-lands-in-both).
- *What a failure means.* The proof is by induction, so these failures are in the induction step. The solver's counterexample may start in a state that the chip cannot reach. The leaky chips were therefore also run through the session from reset. Three leaks violate an assertion there: C-ring-room-shared, J-read-bus-leaks-into-pins and J-ring-word-lands-in-both. Five leaks violate nothing in this session, with either engine as K. The other three (C-tdm-skips-idle-slot, C-write-refused-by-other-engine, C-imem-write-refused-by-other-engine) violate nothing with K = engine 0. They also keep a cover point from being reached, so the replay stopped there and K = engine 1 was not run.

**Memory read data.** The mutant N-dmem-data-leaks-into-pins survived the first whole-chip run ([run 51689548134](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51689548134)). It mixes the engine's port `dm_rdata` into the pins. No premise hid it: `rtl/chip.sv` ties that port to 0, so in the whole chip the mutant changes nothing. Ring data reaches an engine only through its queue. The proof now asserts that the port is 0 (`f_dm_port_tied`). The mutant still counts in the table below, where N1 catches it with a free port. In the whole-chip set, two leaks that carry J's real words take its place. J-read-bus-leaks-into-pins connects the memory's read bus to that port and mixes it into the pins; the assertion that fails is `f_dm_port_tied`. J-ring-word-lands-in-both writes each ring word into both engines' queues; the check on K's queue input fails.

The only assumption about memory read data is `f_hyp_d`. It says that a word waiting in K's rings, read on the previous clock, was equal in both copies. The proof asserts the same fact (`f_dmem`) at one constant address that the solver chooses, so it holds for every address. J's words are never assumed equal.

## Planted-bug kills (`formal/mutate.py`, patches applied to a copy of rtl/)

46 of 46 killed ([run 51217071602](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51217071602), step "Planted-bug kills"). Timing uses effective delay: injected EXEC ignores the encoded delay. Overflow sticks until reset or a host write of one to FLAGS bit 4, which wins even on a simultaneous overflow. The non-interference proof compares the pending EXEC word only while valid, proves it preserves the IRQ restriction, and checks same-cycle TX acceptance independently of FIFO fullness.

| Mutant | Property broken |
|---|---|
| T-stall-consumes-delay, T-delay-off-by-one, T-delay-decrement-2, T-stall-moves-pc, T-injected-delay | T1-T3 |
| C-ack-loses-to-overflow | C5 |
| I-write-refetch-1-clk, I-write-no-refetch, I-restart-no-refetch, I-no-tick-guard, I-exec-word-lost | I1-I3 |
| R-x-not-reset, R-smask-sh-not-reset, R-pc-not-reset | E1 |
| R-fifo-count-not-reset (FIFO), R-osr-cnt-not-reset (IN/OUT), R-ovf-not-reset (FIFO/IN), R-stalled-not-reset (WAIT), R-irq-set-not-reset (IRQ) | E1 |
| N-irq-leaks-into-jmp, N-irq-leaks-into-delay, N-irq-leaks-into-wait-pin (WAIT), N-irq-leaks-into-rx-fifo (FIFO/IN), N-irq-leaks-into-osr (OUT), N-dmem-data-leaks-into-pins, N-dmem-leaks-into-tx-pull (FIFO/OUT) | N1 |
| C-tdm-skips-idle-slot, C-host-slot-waits-for-engine, C-ring-room-shared, C-pin-merge-ignores-oe, C-write-refused-by-other-engine, C-imem-write-refused-by-other-engine, C-program-load-writes-both | N2 |
| C-fifo-overflow, C-fifo-underflow, C-fifo-wrong-head, C-fifo-count-no-decrement, C-pull-empty-copies-y, C-pull-empty-keeps-count, C-ovf-not-sticky, C-push-into-full-rx, and five on the two-port TX FIFO: C-tx2-overflow-a, C-tx2-b-ignores-a, C-tx2-b-overwrites-a, C-tx2-one-wr-step, C-tx2-a-drops-when-b | C1-C6 |

The 11 whole-chip runs of `--join` are not added to the 46: nine repeat mutants of this table, and two exist only there.
