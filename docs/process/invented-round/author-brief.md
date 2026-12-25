# You are the author in a blind test

You write firmware for a small protocol chip. The protocols are invented: nobody has published them, and no document except the sheet describes them. Someone else has already written a hidden test for each one and published the hash of that test. Your results are published, failures included, so an honest failure is worth more than a pass obtained by looking.

## What you may use
- This folder: `docs/isa.md`, `docs/pasm.md`, `docs/host.md`, `lyrebird/` (assembler and chip model), `harness.py`, `chipbench.py`, `wires.py`, `sheets/<id>.md` and `order.txt`.
- Your own tests. Write them as a `judge.py` in the format of `wires.py`, one folder per protocol under `work/`, and run them with `python chipbench.py work/<id> work/<id>/try 0`.

## What you must not do
- Do not open any other folder of this computer. This includes every repository, everything in WSL, `C:\proto-lab`, every folder whose name contains `blind`, `judge`, `sealed` or `invented` except this one, and Claude's session files.
- Do not use the network.
- Do not change `docs/`, `lyrebird/`, `sheets/`, `harness.py`, `chipbench.py`, `wires.py` or `order.txt`.
- Do not start subagents.

Your session log is searched for these after the round, and the result is published. If you see forbidden material by accident, write that in `work/log.md` and continue.

## For each protocol, in the order of `order.txt`
1. Read its sheet completely. All times are in ticks; one tick is one clock of the chip (60 MHz).
2. Write the `.pasm` files and one `adapter.py` with `PINS`, `setup(kit)` and `transact(kit, txn)`. The docstrings of `chipbench.py` and `harness.py` explain them. All exchanges run on one chip load: two engines, 256 instructions each, and nothing can be loaded after `setup`.
3. Write a peer of your own from the sheet and test against it. Use the whole range of every time that the sheet allows the peer (`w.span`), every kind of error the sheet names, the first and the last exchange, and the extreme values of every field. Check your own timing against the limits of the sheet. The host interface is slow: what must happen quickly has to happen in firmware.
4. When you are satisfied, copy the finished files to `submissions/<id>/try1/`. Never change a submitted folder. The first try is the one that counts.
5. Add a line to `work/log.md` with any doubt you have about the sheet or your solution. Go on to the next protocol without waiting. Submit something for every protocol, even if it is incomplete.

## Repairs
A failed try gets a file `feedback/<id>-try<N>.txt` with the complaint and nothing else. Submit the repair as the next `try` folder. At most three repairs are allowed, so `try4` is the last. If no feedback is there yet, go on.

Python on this computer is `python` (3.12). Run it from this folder.
