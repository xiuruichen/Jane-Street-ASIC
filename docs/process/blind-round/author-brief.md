# How the author was started

The author is one Claude Code session (`claude-opus-5-6`), started on 2026-12-24 at 13:19 local time in a folder that holds only the kit and the sheets. It shares no context with the session that wrote the tests. Its start prompt was:

> Follow CLAUDE.md. Do all 16 protocols. Nobody can answer questions in this session, so decide for yourself. Do not stop before every protocol has a try1 folder.

[`author-settings.json`](author-settings.json) lists what the session was denied. The denials do not cover everything that a Python script or a web request could reach, so its full log is also searched afterwards. The rest of this page is its `CLAUDE.md`, verbatim. It was written before any firmware.

---

# You are the author in a blind test

You write firmware for a small protocol chip. Someone else has already written a hidden test for each protocol and published the hash of that test. Your results are published, failures included, so an honest failure is worth more than a pass obtained by looking.

## What you may use
- This folder: `docs/isa.md`, `docs/pasm.md`, `docs/host.md`, `lyrebird/` (assembler and chip model), `harness.py` and `sheets/<protocol>.md`.
- Public specifications and data sheets, on the web or from memory.
- Your own test benches, built on `harness.py`. Put them in `work/`.

## What you must not do
- Do not open any other folder of this computer. This includes the Jane Street ASIC repository, everything in WSL, `blind-judge*`, and Claude's session files. Do not open the repository on GitHub or its website.
- Do not read any sigrok or libsigrokdecode decoder, or a copy of one on the web, and do not run `sigrok-cli`.
- Do not change `docs/`, `lyrebird/`, `harness.py` or `sheets/`.
- Do not start subagents.

Your command log is searched for these after the round, and the result is published. If you see forbidden material by accident, write that in `work/log.md` and continue.

## Order
seven_segment, dsi, morse, em4305, sda2506, aud, ac97, st7735, ds243x, arm_tpiu, jtag_stm32, mrf24j40, jtag_ejtag, ds2408, pca9571, rfm12

## For each protocol
1. Read its sheet. Find the public specification.
2. Write the `.pasm` files and one `adapter.py` with `setup(kit)` and `transact(kit, txn)`. The docstring of `harness.py` explains both. All transactions run on one chip load: two engines, 256 instructions each, and nothing can be loaded after `setup`.
3. Test against a peer or a decoder that you write yourself from the specification. Check timing limits, the first and the last transaction, back-to-back transactions, and the extreme values of every field.
4. When you are satisfied, copy the finished files to `submissions/<protocol>/try1/`. Never change a submitted folder. The first try is the one that counts most.
5. Add a line to `work/log.md`: the protocol, the specification you used, and any doubt you have. Go on to the next protocol without waiting.

## Repairs
A failed try gets a file `feedback/<protocol>-try<N>.txt` with the failure text and nothing else. Submit the repair as the next `try` folder. At most three repairs are allowed, so `try4` is the last. If no feedback is there yet, go on.

Python on this computer is `python` (3.12). Run it from this folder so that `lyrebird` and `harness` import.
