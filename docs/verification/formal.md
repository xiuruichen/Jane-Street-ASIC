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
| C1-C3 FIFO (tx and rx): count in range and equal to an independent queue model, flags and pointers consistent with count, head word is the oldest accepted push | f_fifo.sv | abc pdr | unbounded | ~6 s |
| C4-C6 engine FIFO rules: no RX push when full (unless host pops), no TX pop when empty (unless host pushes), `overflow` sticky and set only by a refused non-blocking PUSH, non-blocking PULL on empty copies X, count 0 | f_fifo.sv | abc pdr | unbounded | (same) |
| E1 one clk after any `clear`, every listed flop (`F_STATE_EQ`), the live FIFO words and the pin/PC outputs are equal in two copies with independent arbitrary state and identical inputs | f_pair.sv `F_RESET` | smtbmc yices | 1-induction, unbounded | 3 s |
| N1 engine-level non-interference: same program, pins and host traffic; `irq_in`, DMEM read data that is not valid and the chain data of an idle chain port differ arbitrarily; from the first clear on, all state (`F_STATE_EQ`, FIFO words, pointer consistency) and every output (pins, chip pins, PC trace, cfg read data, FIFO flags, host rx data, irq pulses, DMEM request) stay equal | f_pair.sv `F_NI` | smtbmc bitwuzla | 1-induction, unbounded | 11 s |
| N2 chip-level isolation, for engine 0 and for engine 1: every input of the engine except `irq_in`, and every pin the other engine does not drive, is independent of the other engine | f_chip_ni.sv, chip_ni.sby `k0`, `k1` | smtbmc bitwuzla | 1-induction, unbounded | 29 s each |
| Lemma for N2: tail = head + count (modulo ring size) for every ring | f_chip_ni.sv `F_PTR`, chip_ni.sby `ptr` | smtbmc bitwuzla | 1-induction, unbounded | 23 s |
| Ring bound: base + size of every ring stays within the 512-word memory, in every reachable state | f_ring_bound.sv | abc pdr | unbounded | |
| Premise of the ring bound: the SPI host never writes two registers on adjacent clks, for any pin activity | f_wr_spacing.sv | abc pdr | unbounded | |
| Ring registers change only on the clk after their set pulse; a chain never targets its own engine | f_ring_set.sv | abc pdr | unbounded | |
| A host request to the rings always names an existing engine, also when the SPI frame does not | f_host_e.sv | abc pdr | unbounded | |
| No CRC width outside 1 to 32 reaches the CRC unit | f_crc_width.sv | abc pdr | unbounded | |
| Memory ring rewrite: the area-optimised rings equal the original ones at their outputs (42 proofs, 10 of them controls that must fail) | dmem_eq/ | see `dmem_eq/run_obs.py` | see script | ~8 min |
| Vacuity covers (stall, max delay, delay countdown, FIFO full/empty/push+pop, overflow, pull empty/non-empty, pins driven in the miters) | all | smtbmc | reached (steps 2-3) | ~10 s |

Assumptions (all of them):
- N1 only: the program does not read the shared IRQ flags: no `IRQ` op, no `WAIT IRQ`, no `JMP IRQ_SET`, in IMEM word or EXEC word (`reads_irq` assume in f_pair.sv). This is the premise of the non-interference claim (an engine that reads IRQ flags is allowed to depend on them) and is stated in docs/isa.md.
- E1 and N1: `clear` is the engine's already-synchronized reset and lasts 1 clk. The 2-flop reset sync and the 3-clk chip budget are not covered (chip level).
- IMEM is a fresh arbitrary word every clk (`imem_q` free), a superset of every program; no coherence assumption.
- Congruence lemma `F_CONGR` (f_state_eq.svh): for each combinational leaf module (shifter, rot16, ks_adder, pin_spread x2), equal inputs give equal outputs. This is a tautology for any combinational module, so it restricts no behaviour; it only gives the solver the lemma it needs to avoid bit-blasting two identical shifters. Its validity depends on those four modules being purely combinational, which `formal/check_leaves.sh` enforces in CI (fails on any `always_ff`, latch, `posedge`/`negedge`, `mem` in them). No other assumption exists. Covers confirm the assumptions do not make the miters vacuous.
- Unimplemented ops/conds are NOPs in the RTL and are proven as such (the sim-only `unimpl_q` is not part of the proofs).

Not proved here (bounded or out of scope):
- Functional correctness of IN/OUT/WAIT/IRQ against the Python model (polarity, thresholds, shifter results): covered by Verilator lockstep and Hypothesis, not by formal. The formal side proves only the FIFO rules, timing contract, reset completeness and non-interference for these ops.
- A flop missing from `F_STATE_EQ` is caught by N1's induction step if it is observable, and by E1 only if listed. Flops that exist in simulation only (`armed_q`, `unimpl_q`, `LYREBIRD_SIM`) are not synthesized in the formal view.

Notes.
- Root cause of the former red CI: the k-induction (depth 3) of the reset miter asserted state equality at every clk after the first clear, so the step required yices to prove two identical 32-bit shifters, adders and pin spreaders equal from independent flop variables (SMT bit-blasting of identical wide shifters, no structural sharing); R4's wider ALU/IN/OUT datapath made that exceed 15 min. Fix: E1 became a 1-step property keyed on the previous clk being a clear (no history needed); N1 got the congruence lemmas above and runs as plain 1-induction.
- Strengthening invariant: T1 for timing; for N1 the full-state equality `F_STATE_EQ` plus FIFO pointer consistency (also proven alone as C2).
- Simulation evidence for reset: the lockstep process builds Verilator with `--x-initial unique` and randomizes every flop before reset.

## Isolation between the engines

**Claim.** Take any two runs of the chip with the same input pins and the same program in engine K. The program and the behaviour of the other engine, J, may differ in any way. Then K's pins are equal on every clock.

**Rules.** The claim holds when all of these are true. Each rule excludes a path that exists on purpose.

| Rule | Why |
|---|---|
| K's program does not use the shared IRQ flags | The flags exist so that engines can signal each other |
| J does not drive K's pins, nor P13 to P15, and K does not read a bidirectional pin that J drives | An engine reads back the output pins, and a pin that J drives is an input pin that differs between the runs |
| The engines' rings do not overlap, and neither engine's output ring is chained to the other (`RX_DEST` = 15) | Chaining sends data from one engine to the other |
| The host sends no `RX_POP` frames for J, and its register writes to J are accepted in both runs or in neither | The length of the reply depends on J's data. A write to a running engine is refused |

**Proof.** It has two halves.

1. *Engine* (N1, `ni.sby`): two copies of the real engine with equal inputs have equal state and outputs. `irq_in` may differ.
2. *Chip* (N2, `chip_ni.sby`): two copies of the unmodified `rtl/chip.sv` get the same input pins. Both engines are replaced by a module that has the ports of the real one and no logic (`engine_abs.sv`, generated from `rtl/engine.sv`; CI fails if the two differ). The solver chooses its outputs freely on every clock. K's outputs are assumed equal in the two copies and J's are not. The proof shows that K's inputs, the writes to K's instruction memory and the pins that J does not drive are equal.

The data memory is modelled as one word at an address the solver chooses, which stands for every address.

**Joining the halves** is a paper argument. Suppose the two runs differ somewhere on K's side, and take the first clock where they do. The chip has no combinational loop (the synthesis check of every layout run reports one as an error), so on that clock some signal differs first, with everything it depends on still equal. If it is an input of K, half 2 is contradicted. If it is an output of K, half 1 is.

**Checks on the proof itself.** The run fails if the count of free signals is lower than expected, so a tool that ties the engine outputs to a constant is noticed. Cover tasks reach a state where ring data lands for K, and one where the host pushes data for it. The six mutants under N2 below each open a hidden path between the engines, and each is caught.

## Planted-bug kills (`formal/mutate.py`, patches applied to a copy of rtl/)

40 of 40 killed (CI step "Planted-bug kills" of the [`formal` workflow](https://github.com/xiuruichen/Jane-Street-ASIC/actions/workflows/formal.yaml)). Timing uses effective delay: injected EXEC ignores the encoded delay. Overflow sticks until reset or a host write of one to FLAGS bit 4, which wins even on a simultaneous overflow. The non-interference proof compares the pending EXEC word only while valid, proves it preserves the IRQ restriction, and checks same-cycle TX acceptance independently of FIFO fullness.

| Mutant | Property broken |
|---|---|
| T-stall-consumes-delay, T-delay-off-by-one, T-delay-decrement-2, T-stall-moves-pc, T-injected-delay | T1-T3 |
| C-ack-loses-to-overflow | C5 |
| R-x-not-reset, R-smask-sh-not-reset, R-pc-not-reset | E1 |
| R-fifo-count-not-reset (FIFO), R-osr-cnt-not-reset (IN/OUT), R-ovf-not-reset (FIFO/IN), R-stalled-not-reset (WAIT), R-irq-set-not-reset (IRQ) | E1 |
| N-irq-leaks-into-jmp, N-irq-leaks-into-delay, N-irq-leaks-into-wait-pin (WAIT), N-irq-leaks-into-rx-fifo (FIFO/IN), N-irq-leaks-into-osr (OUT), N-dmem-data-leaks-into-pins, N-dmem-leaks-into-tx-pull (FIFO/OUT) | N1 |
| C-tdm-skips-idle-slot, C-host-slot-waits-for-engine, C-ring-room-shared, C-pin-merge-ignores-oe, C-write-refused-by-other-engine, C-imem-write-refused-by-other-engine | N2 |
| C-fifo-overflow, C-fifo-underflow, C-fifo-wrong-head, C-fifo-count-no-decrement, C-pull-empty-copies-y, C-pull-empty-keeps-count, C-ovf-not-sticky, C-push-into-full-rx, and five on the two-port TX FIFO: C-tx2-overflow-a, C-tx2-b-ignores-a, C-tx2-b-overwrites-a, C-tx2-one-wr-step, C-tx2-a-drops-when-b | C1-C6 |
