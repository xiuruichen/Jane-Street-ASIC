# Formal verification (F1a)

Tools: SymbiYosys (sby) with oss-cad-suite 2026-12-09 (Yosys 0.71, yosys-slang plugin for `bind` and hierarchical
references). Run everything with `formal/run.sh` after `. scripts/env.sh`. `rtl/` is not touched: checkers attach with
`bind engine ...` (`formal/f_timing.sv`) or wrap two engine copies (`formal/f_pair.sv`).

## Properties (engine as of R3; R4 ops are NOP stubs)

| Property | File | Engine | Status | Runtime |
|---|---|---|---|---|
| T1 invariant `ticks + delay_left_q == d_exp`, `ticks <= d_exp` | f_timing.sv | abc pdr | proven, unbounded | 4 s (whole task) |
| T2 an execute happens exactly on the (1 + delay)-th go tick after the last completion; no go tick means no execute | f_timing.sv | abc pdr | proven, unbounded | (same) |
| T3 a stalled execute completes nothing, leaves delay_left at 0 and holds pc | f_timing.sv | abc pdr | proven, unbounded | (same) |
| E1 after the first `clear`, every flop and every output is equal in two copies with independent power-up state | f_pair.sv `F_RESET` | smtbmc yices, k-induction depth 3 | proven, unbounded | 58 s |
| N1 engine-level non-interference: same program, pins, host traffic; arbitrary different `irq_in` and DMEM port inputs (program has no IRQ op, WAIT IRQ, JMP IRQ_SET). Pins (engine and chip view), PC trace (`imem_addr`), all outputs and all state stay identical | f_pair.sv `F_NI` | smtbmc yices, k-induction depth 3 | proven, unbounded | 102 s |
| Vacuity covers (stall, max delay, stall ending with delay, delay countdown; pins driven) | both | smtbmc | all reached (steps 2-3) | 2 s |

Notes.
- IMEM is a fresh arbitrary word every clk (`imem_q` free), a superset of every program; no coherence assumption is needed.
- The proof starts at the first `clear` (the design powers up in an arbitrary state). Restart resets the counters like the RTL.
- Strengthening invariant: T1 (the RTL delay counter is tied to an independent up-counter). For N1 the full-state equality `F_STATE_EQ` (formal/f_state_eq.svh) is the invariant; a flop missing from the list makes the induction step fail, not pass silently.
- Reset window: the engine's `clear` is the already synchronized reset, 1 clk. The chip-level 3-clk budget (rst_n sync) is checked when the chip is reachable (R6). Simulation evidence: the lockstep process builds Verilator with `--x-initial unique` and randomizes every flop before reset.
- "Host config writes to the other engine's regmap block" cannot be expressed at engine level (an engine only sees its own bus). The chip-level miter (after R5/R6) reuses f_pair.sv: two chip copies, engine j != k host/config traffic differs, `F_STATE_EQ` applied to engine k.

## Planted-bug kills (`formal/mutate.py`, patches applied to a copy of rtl/)

| Mutant | Property broken | Result |
|---|---|---|
| T-stall-consumes-delay (delay loaded on a stalled tick) | T1, T3 | killed |
| T-delay-off-by-one (`i_delay + 1`) | T1 | killed |
| T-delay-decrement-2 | T1 | killed |
| T-stall-moves-pc (`adv = execute`) | T3 | killed |
| R-x-not-reset | E1 | killed |
| R-smask-sh-not-reset | E1 | killed |
| R-pc-not-reset (fetch.sv) | E1 | killed |
| N-irq-leaks-into-jmp (JMP !X reads irq_in) | N1 | killed |
| N-dmem-data-leaks-into-pins | N1 | killed |
| N-irq-leaks-into-delay | N1 | killed |

10 of 10 killed, each in 2-3 s.

## RTL hook requests
None needed so far: every internal signal was reachable through `bind` and hierarchical references. Wanted when R4/Phase 3 land: nothing yet; revisit for FIFO/CRC state in `F_STATE_EQ` (add the new flops to the list).
