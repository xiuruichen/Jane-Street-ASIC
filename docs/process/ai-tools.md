# AI tools used

The competition submission asks for a description of the AI tools used. This
page is that description. It is deliberately specific about which tool did what,
because the same tools wrote both the golden model and the RTL, and that is a
correctness risk we had to design around.

## Tools and roles

| Tool | Model family | Role in this project |
|---|---|---|
| Claude Code | Anthropic Claude (Opus for planning and review, Sonnet for implementation) | Principal implementation agent. Wrote most of the Python golden model, the assembler, the firmware tests, the SystemVerilog, the formal harnesses, the CI workflows and the documentation. Ran in WSL2 Ubuntu 24.04 against the real toolchain. |
| OpenAI Codex | OpenAI GPT-5 family | Principal engineer and technical reviewer. Made architecture calls, wrote the phase plans, reviewed RTL and flow decisions, and reviewed the write-up. |
| OpenCode | DeepSeek V4.1 Flash | Independent audit and research sessions: CI triage, repository consistency checks, competitor research and a living competitive audit that is kept privately. |
| Human | — | The project manager. Scope, schedule, money, accounts, hardware decisions and the final call on every ruling. No HDL, FPGA or ASIC-flow background; technical calls are made by the agents and stated plainly. |

All agents ran with shell, file and CI access on the machines the PM provided.
No secrets are stored in the repository, and every committed change is visible
in the public history. Results quoted in the documentation carry a CI run ID, a
command or a file path; where a number is local-only, it says so.

## What the AI wrote

- `sw/lyrebird/`: the executable ISA (`isa.py`), engine and chip models, SPI
  target, DMEM, assembler, timing analysis and the test suite.
- `rtl/`: the SystemVerilog engine and chip blocks.
- `formal/`: SymbiYosys harnesses, the non-interference miter and the mutation
  runner.
- `test/`, `scripts/` and `.github/workflows/`: lockstep, gate-level, hardening
  and CI plumbing.
- `docs/`: the specification, plans, verification records, notebook and
  write-up, including this page.

## Controls on AI-written code

Because the model and the RTL share authors, agreement between them is not
independent evidence. The project therefore uses:

1. **A written specification first.** `docs/isa.md` is normative, and the model
   is its executable form. RTL bugs are judged against the spec, not against
   the model alone.
2. **Lockstep co-simulation with Hypothesis shrinking.** Verilator runs as a
   persistent process; 179 of the 206 model state elements are compared every
   clock, and the rest are checked through the pins; failing random programs shrink to a minimal reproducer.
3. **Unbounded formal proofs on the RTL.** Any-program retire timing, reset
   independence, FIFO invariants and engine-level non-interference, all in CI.
4. **Mutation testing.** Planted bugs in the RTL and in the formal harnesses
   check that the proofs and tests can fail. The counted campaign reports the
   kill rate and names the survivors.
5. **Independent oracles.** sigrok, Scapy, tshark, rtl_433, multimon-ng and CRC
   libraries take part in checking 97 of the 120 programs. They do not share
   code with the model or the RTL. The other 23 have only our own reading of
   the specification (`docs/protocols.md`).
6. **Gate-level simulation** of the hardened netlist: the firmware tests are
   replayed on it pin for pin, without gate delays (`docs/verification/gate-level.md`).
7. **Fresh-context reviews.** The judge reviews in `docs/process/judge-log.md`
   were run by agents that did not write the code under review, against the
   published rubric. Their criticisms and the resulting actions are public.
8. **Claim hygiene.** Status claims carry a date and an artefact. The
   competitive audit records every stale or inflated claim found and what
   replaced it.

## What is not AI-generated

The competition rules, the Tiny Tapeout flow, the IHP PDK, LibreLane, Yosys,
Verilator, SymbiYosys, sigrok, Scapy and the reference protocol specifications
are third-party work. The design decisions, mistakes and negative results are
ours; `docs/writeup/notebook.md` records the failures alongside the successes.

## Reproducing the claims

`README.md` links each claim to a workflow run, a document or a command.
A competitive audit of which claims have an artefact and which are still
model-only is kept privately.
