# RTL mutation results

`scripts/mutate.py` holds 22 planted mutations and all 22 are killed by the lockstep suite (CI run 49893283065, `49d5fef`, Hypothesis `ci` profile, derandomized). The table below was generated on 2026-12-11 for the first 15; rows 16 to 22 were added by hand from `scripts/mutate.py` and the `[16/22]` to `[22/22]` lines of that run's log, because the script rewrites only the top of this file.

Each mutation is applied to the RTL, the Verilator process is rebuilt, and the lockstep suite must fail. The program column is the Hypothesis-shrunk failing input of the random test (pasm). A survivor is a harness gap and must be fixed in the stimulus or the checks.

| # | Mutation | Bug class | Result | Caught by | Shrunk program |
|---|---|---|---|---|---|
| 1 | MOV REV bit order | per-byte instead of full 32-bit reversal in the shared shifter | killed | directed: test_mov_every_src_and_op; random 500-clk | e0: nop / e1: set x, 1; mov x, ::x; nop / first diff at clk 17: e1_x |
| 2 | X_DEC post-decrement | JMP X-- tests x-1 instead of x | killed | directed: test_jmp_x_dec_loop_decrements_also_when_not_taken; random 500-clk | e0: nop / e1: L0:; jmp x-- L0 / first diff at clk 16: e1_pc |
| 3 | side-set on a stalled instruction | side-set decided on the stall of this tick instead of the first tick | killed | directed: test_wait_stalls_without_timeout; random 500-clk | e0: nop / e1: wait 1 pin 0 / first diff at clk 16: e1_pins_oe, e1_side_on, out_uio_oe |
| 4 | JTAB width mask | width 0 (= 8 bits) masks to 7 bits | killed | directed: test_jtab | - |
| 5 | JTAB base wrap | base + index becomes base OR index (no carry into the wrap) | killed | directed: test_jtab; random 500-clk | e0: nop / e1: mov isr, ~null; L1:; jtab L1, 0, 8 / first diff at clk 17: e1_pc |
| 6 | MATCH window | MATCH looks at the oldest instead of the newest 16 ISR bits | killed | directed: test_match_uses_the_newest_16_isr_bits | - |
| 7 | SETR TMR priority | the decrement wins over a SETR TMR on the same tick | killed | directed: test_setr_tmr_wins_over_the_decrement; random 500-clk | e0: nop / e1: setr tmr, 2 / first diff at clk 18: e1_tmr |
| 8 | WAIT alt path | the alternate pc is taken on a timeout even when the condition is met | killed | directed: test_wait_with_timeout_enabled_but_condition_met_falls_through (added in this round after the first run showed only the random test caught it); random 500-clk | e0: nop / e1: L0:; wait 0 pin 0 timeout L0 / first diff at clk 16: e1_pc |
| 9 | ALU SUB carry-in | SUB without the +1 of the two's complement | killed | directed: test_alu; random 500-clk | e0: sub x, 0 / e1: nop / first diff at clk 16: e0_x |
| 10 | illegal MOV op | the reserved MOV op 3 is not recognised (executes instead of NOP + flag) | killed | directed: test_illegal_word_is_a_nop_with_a_sticky_flag; random 500-clk | e0: nop / e1: .word 0x28006000 / first diff at clk 16: e1_flags_illegal |
| 11 | X_DEC not taken | JMP X-- does not decrement when x is zero (the model wraps to 0xFFFFFFFF) | killed | directed: test_jmp_x_dec_loop_decrements_also_when_not_taken; random 500-clk | e0: L0:; jmp x-- L0 / e1: nop / first diff at clk 16: e0_x |
| 12 | side-set vs OUT/SET priority | an OUT/SET 1 beats a side-set 0 on the chip outputs | killed | directed: test_side_set_overrides_set_pins_and_forces_oe; random 500-clk | e0: set pins, 1 / e1: nop / first diff at clk 19: out_uio |
| 13 | PIN_SIDE shadow removed | chip outputs use the live side-set mask (no one-clk model-order shadow) | killed | directed: test_jmp_loop_lockstep; random 500-clk | e0: nop / e1: nop / first diff at clk 17: out_uio_oe |
| 14 | DIV shadow compare | a host DIV write is compared with the live period instead of the last written config | killed | directed: test_host_div_write_is_compared_with_the_config_not_the_live_period | - |
| 15 | MOV PINS gather base | MOV src PINS rotates by jmp_pin instead of in_base | killed | directed: test_mov_src_pins_rotates_by_in_base_random_pins; random 500-clk | e0: nop / e1: mov x, pins / first diff at clk 18: e1_x |
| 16 | autopush threshold off-by-one | IN autopush fires at isr_cnt + n > threshold instead of >= | killed | directed: test_chip_spi_lockstep; random 500-clk | - |
| 17 | PULL-empty copies X | a non-blocking PULL on an empty FIFO copies Y instead of X into the OSR | killed | directed: test_pull_nonblocking_on_empty_copies_x; random 500-clk | - |
| 18 | FIFO full flag | the FIFO reports full one word early | killed | directed: test_chip_spi_lockstep; random 500-clk | - |
| 19 | WAIT IRQ timeout alt | a WAIT IRQ never takes its timeout alternate pc (stalls on instead) | killed | directed: test_wait_irq_timeout_takes_the_alternate_pc; random 500-clk | - |
| 20 | IRQ clear race | a set and a clear of the same flag in one clk: the set wins instead of the clear | killed | directed: test_chip_spi_irq_w1c_race; random 500-clk | - |
| 21 | OSRE cond | OSRE is true only above the pull threshold (> instead of >=) | killed | directed: test_autopull_refills_from_the_tx_fifo; random 500-clk | - |
| 22 | OUT PC value | OUT PC jumps to the unshifted, unmasked OSR instead of the value shifted out | killed | directed: test_out_pc_jumps; random 500-clk | - |

The general random mix is only marginally sensitive to a few of these: the first table run passed the 500-clk random test with #4 JTAB width mask, #6 MATCH window and #14 DIV shadow compare in place, run 50912376011 killed all 22 by random stimulus alone, and run 51014296768 let #6 through again with no RTL or generator change. A MATCH probe is in about one random program pair in twenty (81 of 1500), and the derandomized example stream shifts when a new test file imports another local module. `test_random_probes_lockstep` (programs made only of corner probes, fast ticks) closes this for #6: it is killed for 8 of 8 seeds at 30 examples each; the `ci` profile runs 250.

## dmem_rings: room1 vs room2 (R7b follow-up)

Two mutants of `rtl/dmem_rings.sv` survived the lockstep suite: replacing the landing-adjusted TX room check (`tx_room2` when a read for that engine lands this clk) by `tx_room1`, in `room_e` (slot owner's own TX read) and in `room_d` (chain-to-FIFO target). Result: equivalence, not a test gap. A directed test for "ram_q landing and chain_w into the same TX FIFO in one clk with 1 slot free" is unreachable, so none exists.

Proof (`formal/dmem_room.sby`, tasks n2 and n3, k-induction, pass; invariants in `dmem_rings.sv` under `ifdef FORMAL`):
- A read is issued only in the owner's slot, with `tx_size[e] != 0`, and is dropped by set_tx/set_rx/flush_tx of that engine. A landing read therefore has `rdp_e != slot` (it lands the clk after its own slot, N+1 >= 3 slots), so `room_e` never needs room2.
- A landing read for engine j needs `tx_size[j] != 0` still (size changes only after a set_tx pulse, which cancels the read). Chain-to-FIFO needs `tx_size[dj] == 0`. So the landing and a chain push into one FIFO cannot coincide, so `room_d` never needs room2.
- Assumed of the regmap: `tx_size[k]` changes only in the clk after a `set_tx[k]` pulse (or clear). Both mutants are equivalent under that contract. The RTL keeps the room2 terms (conservative, no change from the lockstep-verified version).

## Generated campaigns in total

This table covers every mutant that the tool generates for these nine modules, on the frozen RTL. In this campaign, 16 more mutants were rejected by lint and are not counted; the older campaigns below have their own counts.

| Module | Valid mutants | Killed | Survived | Equivalent, no assumption | Equivalent under a proven rule | Equivalent under an unproven rule | Kill rate |
|---|---|---|---|---|---|---|---|
| crc_core | 150 | 141 | 9 | 8 | 1 | 0 | 94.0% |
| crc_reg | 27 | 27 | 0 | 0 | 0 | 0 | 100.0% |
| crc_actmux | 80 | 80 | 0 | 0 | 0 | 0 | 100.0% |
| line_tx | 833 | 789 | 44 | 41 | 0 | 3 | 94.7% |
| line_rx | 681 | 651 | 30 | 25 | 0 | 5 | 95.6% |
| shifter | 75 | 69 | 6 | 6 | 0 | 0 | 92.0% |
| fetch | 147 | 142 | 5 | 5 | 0 | 0 | 96.6% |
| dmem_rings | 1,367 | 1,221 | 146 | 110 | 36 | 0 | 89.3% |
| divider | 114 | 109 | 5 | 5 | 0 | 0 | 95.6% |
| **total** | **3,474** | **3,229** | **245** | 200 | 37 | 8 | **92.9%** |

Every survivor is classified as equivalent. 8 of the 245 are equivalent only under a rule about how the engine uses the line coder that no proof enforces yet.

The numbers come from two steps, because the first one found a hole in our own test bench:

1. CI run [51169400944](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51169400944) ran all 3,474 mutants. It killed 3,193 and left 281, and its gate failed because 36 of those were not equivalent.
2. All 36 were in logic added late for timing: the predicted next buffer counts of the two line coders (`rx_cnt_nx`, `ltx_cnt_nx`), which the module bench left unconnected, and the zero padding of the 16-bit CRC bank. The bench (`test/lockstep/coder/spec.py`) now checks on every clk that each predicted count equals the count one clk later, and that the padding is zero. The unmodified RTL passes, and all 36 mutants are killed. CI run [51287898191](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/51287898191) then repeated the three modules concerned (`line_tx`, `line_rx`, `crc_actmux`) with the extended bench: 1,520 of 1,594 killed, all 74 survivors classified, gate green.

The two sections below describe the method and the earlier campaigns, on older RTL.

## Method, and the first coder campaign (`scripts/mutgen`, CI workflow `mutation`)

Numbers below come from CI run 49595971735 (workflow_dispatch on branch `mutation2` at dcbdac6, whose RTL, mutgen and
workflow files are identical to main 5bf1b2e): gate on, 40 shards, every module exhaustive (no sampling). This section is
maintained by hand: `scripts/mutate.py` rewrites only the table above and keeps every `##` section below it.

A mutant is one text edit of one RTL file (operators: binop, redswap, notdrop, const_inc/dec/flip, stuck0/1, use0/1,
cond_neg/true/false, tern_neg/swap, drop), kept only if Verilator lint accepts it. The oracle stages run cheapest first and
stop at the first kill: a latch/select-range lint (Verilator `-Wall`, kills on LATCH or SELRANGE), then unit tests, SymbiYosys
proofs, and the lockstep suites against the Python model. A survivor must be proven equivalent (`scripts/mutgen/classified.json`,
proof tool `scripts/mutgen/prove.py`) or the gate fails. Equivalents stay in the raw denominator.

| module | unique mutants | coverage | valid | killed | survived | equiv (unconditional) | equiv (enforced contract) | equiv (contract pending) | unclassified | raw kill rate | adjusted |
|---|---|---|---|---|---|---|---|---|---|---|---|
| crc_core | 152 | exhaustive | 150 | 141 | 9 | 8 | 1 | 0 | 0 | 94.0% | 100.0% |
| crc_reg | 27 | exhaustive | 27 | 27 | 0 | 0 | 0 | 0 | 0 | 100.0% | 100.0% |
| crc_actmux | 70 | exhaustive | 70 | 70 | 0 | 0 | 0 | 0 | 0 | 100.0% | 100.0% |
| line_tx | 820 | exhaustive | 820 | 776 | 44 | 41 | 0 | 3 | 0 | 94.6% | 100.0% |
| line_rx | 668 | exhaustive | 668 | 638 | 30 | 25 | 0 | 5 | 0 | 95.5% | 100.0% |
| shifter | 76 | exhaustive | 75 | 69 | 6 | 6 | 0 | 0 | 0 | 92.0% | 100.0% |
| fetch | 73 | exhaustive | 71 | 69 | 2 | 2 | 0 | 0 | 0 | 97.2% | 100.0% |
| **total** | 1886 | | 1881 | 1790 | 91 | 82 | 1 | 8 | 0 | **95.2%** | **100.0%** |

Raw kill rate 95.2% (1790/1881); excluding all classified equivalents 100.0% (equivalents stay in the raw denominator).
Mutants not run: 0. 5 mutants were rejected by lint (invalid) and are not counted as valid.

Equivalents by class, over the whole `classified.json` (107 entries, a superset of the survivors above):
- unconditional `equivalent`: 95. Proofs are an identical elaborated netlist after `prep; flatten; opt_clean -purge`
  (assertion-only code, lint sinks, dead logic), a yosys `equiv_induct`, or an unbounded `sby abc pdr` sequential miter
  of original against mutant behind the real config store (`scripts/mutgen/prove_miter.py`) with no assumption.
- `equivalent_under_contract`, enforced: 2 (contract `crc_width_1_32`, proven on the RTL by `formal/crc_width.sby`, with
  planted-bug kills in `formal/crc_width_bug.sh`).
- `equivalent_under_contract`, pending: 10. The contracts are `dont_care_outputs` (dec_bit only with dec_valid, buffer bits
  at or above the count), `port_operand_limits` (a TX push fits the 32-bit buffer, an RX pop is at most rx_cnt) and their
  combination. They are rules about how the engine uses the coder. The coder is in the engine now, and lockstep exercises the
  rules, but no proof enforces them yet, so these 10 stay marked as pending.
- A dropped combinational default (a latch) and an out-of-range bit select are not accepted as equivalent: they are real
  hardware faults and are killed by the lint stage.

Not in the generated campaign: the engine control logic, the host interface and the chip top. The engine is covered by the 22
planted mutations in the first table.

## Memory rings and divider campaign

CI run 50964208448 (branch `mutation5` at e27a1c9), exhaustive over `rtl/dmem_rings.sv` and `rtl/divider.sv`:

| module | valid | killed | survived | equiv (unconditional) | equiv (enforced contract) | unclassified | raw kill rate | adjusted |
|---|---|---|---|---|---|---|---|---|
| dmem_rings | 1367 | 1221 | 146 | 110 | 36 | 0 | 89.3% | 100.0% |
| divider | 114 | 109 | 5 | 5 | 0 | 0 | 95.6% | 100.0% |
| **total** | 1481 | 1330 | 151 | 115 | 36 | 0 | **89.8%** | **100.0%** |

2 mutants were rejected by lint and are not counted. The run itself left 32 `dmem_rings` survivors unclassified; they were
proven afterwards, so its own gate shows them as open.

Those 32 change a signal that no consumer reads at that moment, for example the RAM address while the RAM is not enabled, or
they need an input the chip cannot produce. `formal/dmem_eq/run_obs.py` proves each one with an unbounded miter against the
original (N=2). Control outputs must match on every clk, and a payload must match whenever its valid signal is high. Ten
mutants that the lockstep tests kill go through the same miter and must fail; all ten do.

The miter assumes four rules about its inputs, and each is proven on the RTL: base + size <= 512 (`formal/ring_bound.sby`),
a ring size changes only after its set pulse and RX_DEST never names the engine itself (`formal/ring_set.sby`), and a host
request always names an existing engine, even when the SPI host sends an index that does not exist (`formal/host_e.sby`).
