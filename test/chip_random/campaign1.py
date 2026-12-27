"""Campaign 1: random host traffic on the real lyrebird_top.

Each seed gives these cases, all replayed on the RTL:
  A  random instruction words, configuration, rings and host frames; resets and ena at random clks. Lockstep only.
  B  echo and forwarding firmware (plan.FamilyB). Lockstep and scoreboard.
  S  engine 0's word and a host push reach engine 1's TX FIFO within a few clks of each other. Lockstep and scoreboard.
     Only every fourth seed.

Lockstep: every output on every clk equals the golden model (sw/lyrebird Chip).
Scoreboard (check_b): uses only the frames the host sent and the RTL outputs, never the model:
  - the words read back equal the words sent, in order for each sender, none lost or repeated;
  - the bytes engine 1 strobes on P0-P7 equal the low bytes of the words read back from it;
  - DMEM words that belong to no ring still hold what the host wrote (every fourth seed).

usage: campaign1.py BIN SEED_FROM SEED_TO [--steps N] [--ops N] [--json FILE]
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bench import (Bench, eng_reg, DIV, FIFO, TX_BASE, TX_SIZE, RX_BASE, RX_SIZE, G_CTRL, G_ERR_FLAGS,  # noqa: E402
                   G_IRQ_FLAGS)
from plan import FamilyB, ring_layout  # noqa: E402
from run import rtl_run, lockstep, read_words  # noqa: E402

P13 = 1 << 3   # uo_out[3]


@dataclass
class Case:
    """One stimulus. check(out) returns (number of violated checks, counts); None = lockstep only."""
    name: str
    seed: int
    bench: Bench
    check: Callable | None = None
    counts: dict = field(default_factory=dict)


def check_b(fb: FamilyB, out) -> tuple[int, dict]:
    exp = {(e, src): [] for e in (0, 1) for src in (0, 1)}    # (engine that echoes, sender) -> words
    got = {0: [], 1: []}
    for fr in fb.b.frames:
        if fr.kind == "TX_PUSH":
            k = len(fr.words_in)
            if fr.aborted:      # a word counts once its 32nd bit was clocked in
                k = max(0, (len(fr.rises) - 8 * fr.hdr_len) // 32)
            exp[fr.route, fr.eng] += fr.words_in[:k]
        elif fr.kind == "RX_POP":
            words = read_words(out, fr)
            if fr.unf_read and read_words(out, fr.unf_read)[0] & fr.unf_mask:
                words = []      # the chip reported that this pop found nothing
            got[fr.eng] += words
    bad = 0
    for (e, src), want in exp.items():
        bad += [w for w in got[e] if w >> 8 & 1 == src] != want
    strobes = [out[k][1] for k in range(1, len(out)) if out[k][0] & P13 and not out[k - 1][0] & P13]
    bad += strobes != [w & 0xFF for w in got[1]]
    n_guard = 0
    for fr in fb.guard_reads:
        words = read_words(out, fr)
        bad += words != fb.guard_mem[fr.addr:fr.addr + fr.rx_bits // 32]
        n_guard += len(words)
    return bad, dict(words_sent=sum(map(len, exp.values())), words_read=len(got[0]) + len(got[1]),
                     strobes=len(strobes), guard_words=n_guard)


def case_b(seed: int, steps: int) -> Case:
    fb = FamilyB(seed, steps=steps, guard=seed % 4 == 0)
    b = fb.run()
    return Case("B", seed, b, lambda out: check_b(fb, out), dict(drains=fb.drains, drain_retries=fb.drain_rounds))


def case_s(seed: int, trials: int) -> Case:
    # engine 0 needs at least two ticks for a word. The aimed host frame takes 206 clks, so two ticks must take longer.
    fb = FamilyB(seed, abort_p=0, layout=[(0, 0), (0, 0), (0, 0), (100, 9)], div={0: 110, 1: 2}, fixed_sck=(2, 2))
    b = fb.run_sweep(trials)
    return Case("S", seed, b, lambda out: check_b(fb, out), dict(same_clk_pushes=fb.both, drains=fb.drains, drain_retries=fb.drain_rounds))


def random_word(r: random.Random) -> int:
    """A random instruction word. One in ten has a reserved opcode; most delays are short."""
    op = r.randrange(17) if r.random() < 0.9 else r.randrange(17, 32)
    delay = r.choice([0, 0, 0, 1, 2, r.randrange(32)])
    return op << 27 | delay << 22 | r.getrandbits(22)


def case_a(seed: int, ops: int) -> Case:
    r = random.Random(seed ^ 0xA5A5)
    b = Bench(seed, peer_ui=r.random() < 0.5, peer_uio=r.random() < 0.5)
    counts = Counter()
    fast = dict(sck_fixed=(2, 2))
    regs = (0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x1C, 0x20, 0x24, 0x28, 0x2C, 0x30, 0x34, 0x38, 0x3C, 0x40, 0x44, 0x48,
            0x4C, 0x50, 0x54, 0x58, 0x5C, 0x60, 0x64, 0x68, 0x6C, 0x70, 0x74, 0x78, 0x7C, 0x80, 0x84, 0x88)
    addrs = [G_IRQ_FLAGS, G_ERR_FLAGS, 0x10, G_CTRL] + [eng_reg(e, o) for e in (0, 1) for o in regs]

    def configure() -> None:
        b.ctrl(halt=3, **fast)
        for e in (0, 1):
            b.write_reg(eng_reg(e, DIV), [r.choice([1, 2, 3, 5, 9])], **fast)
            b.write_reg(eng_reg(e, FIFO), [2], **fast)   # the depth is fixed at 2 in the chip; the model follows the register
        for idx, (base, size) in enumerate(ring_layout(r)):
            rb, rs = (TX_BASE, TX_SIZE) if idx % 2 == 0 else (RX_BASE, RX_SIZE)
            b.write_reg(eng_reg(idx // 2, rb), [base], **fast)
            b.write_reg(eng_reg(idx // 2, rs), [size], **fast)
        b.ctrl(run=r.choice([1, 2, 3, 3]), **fast)

    def step() -> None:
        c = r.random()
        ab = {"abort_at": r.randint(0, 60)} if r.random() < 0.1 else {}
        e = r.choice([0, 1])
        if c < 0.20:
            b.tx_push(e, [r.getrandbits(32) for _ in range(r.randint(1, 4))], **ab)
        elif c < 0.38:
            b.rx_pop(e, r.randint(1, 3), **ab)
        elif c < 0.48:
            b.read_reg(r.choice(addrs), r.randint(1, 2), **ab)
        elif c < 0.56:
            b.write_reg(r.choice(addrs), [r.getrandbits(r.choice([4, 9, 32]))], **ab)
        elif c < 0.62:
            b.write_dmem(r.randint(0, 1023), [r.getrandbits(32) for _ in range(r.randint(1, 3))], **ab)
        elif c < 0.68:
            b.read_dmem(r.randint(0, 1023), r.randint(1, 3), **ab)
        elif c < 0.71:
            b.status(**ab)
        elif c < 0.76:
            b.ctrl(run=r.getrandbits(2), halt=r.choice([0, 0, 1, 2]), step=r.getrandbits(2), restart=r.choice([0, 0, 1, 2, 3]))
        elif c < 0.81:
            b.exec_(e, random_word(r), **ab)
        elif c < 0.84:
            b.ctrl(halt=1 << e)
            b.write_imem(e, r.randrange(256), [random_word(r) for _ in range(r.randint(1, 3))], **ab)
            b.ctrl(run=1 << e, restart=r.getrandbits(1) << e)
        elif c < 0.86:
            b.rst_at[b.now + r.randint(0, 250)] = r.choice([1, 1, 2, 3, 10])     # usually inside one of the next frames
            for _ in range(r.randint(1, 3)):
                b.tx_push(e, [r.getrandbits(32)])
                b.read_dmem(r.randint(0, 511), 1)
            configure()
        else:
            b.idle(r.choice([0, 1, 3, 17, 60, 200]))

    b.idle(seed % 3)
    b.ena_rng = random.Random(seed) if r.random() < 0.7 else None
    b.ctrl(halt=3)
    # memory that nobody has written is undefined, so the host fills all of it; resets later keep the contents
    b.write_dmem(0, [r.getrandbits(32) for _ in range(512)], **fast)
    for e in (0, 1):
        b.write_imem(e, 0, [random_word(r) for _ in range(256)], **fast)
    configure()
    try:
        for _ in range(ops):
            step()
        b.idle(30)
    except ValueError as err:
        # the model refuses a few configurations that docs/isa.md rules out; the run is compared up to that clk
        if "CRC" not in str(err):
            raise
        counts["stopped_by_model"] += 1
        n = len(b.exp)
        del b.ui[n:], b.uio[n:], b.ctl[n:]
    counts["resets"] += b.n_resets
    return Case("A", seed, b, None, dict(counts))


def cases(seed: int, steps: int, ops: int):
    yield case_b(seed, steps)
    yield case_a(seed, ops)
    if seed % 4 == 0:
        yield case_s(seed, 21)


def verdict(binary: Path, case: Case) -> tuple[int, int | None, int, dict]:
    """Replay a case: (clks that differ from the model, first such clk, violated scoreboard checks, counts)."""
    b = case.bench
    out = rtl_run(binary, case.seed, b.ui, b.uio, b.ctl)
    n, first = lockstep(b.exp, out)
    bad, info = case.check(out) if case.check else (0, {})
    return n, first, bad, info


def tally(tot: Counter, case: Case, info: dict) -> None:
    b = case.bench
    tot["clks"] += len(b.ui)
    tot[f"clks_{case.name}"] += len(b.ui)
    tot[f"cases_{case.name}"] += 1
    for f in b.frames:
        tot["frames_aborted" if f.aborted else "transactions"] += 1
        if f.kind == "TX_PUSH" and f.rises:
            tot[f"push_ends_at_slot_{(f.rises[-1]) % 3}"] += 1
    for src in (info, case.counts):
        for k, v in src.items():
            tot[k] += v


def report(tot: Counter, fails: list, a: argparse.Namespace) -> int:
    """Prints the result and writes it to a.json. `run` holds the arguments, seeds included, that repeat the run."""
    path = a.json
    res = dict(run={k: str(v) for k, v in vars(a).items()}, totals=dict(tot), n_fails=len(fails), fails=fails)
    print(json.dumps(res, indent=1, sort_keys=True))
    if path:
        Path(path).write_text(json.dumps(res, indent=1, sort_keys=True) + "\n")
    return 1 if fails else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bin", type=Path)
    ap.add_argument("seed_from", type=int)
    ap.add_argument("seed_to", type=int)
    ap.add_argument("--steps", type=int, default=150)
    ap.add_argument("--ops", type=int, default=300)
    ap.add_argument("--json", default=None)
    a = ap.parse_args()
    tot, fails = Counter(), []
    for seed in range(a.seed_from, a.seed_to):
        try:
            todo = list(cases(seed, a.steps, a.ops))
        except Exception as err:        # a broken stimulus is a failure of the campaign, and the other seeds still run
            fails.append(dict(seed=seed, error=repr(err)))
            print("FAIL", fails[-1], flush=True)
            continue
        tot["seeds"] += 1
        for case in todo:
            n, first, bad, info = verdict(a.bin, case)
            tally(tot, case, info)
            if n or bad:
                fails.append(dict(case=case.name, seed=seed, lockstep_clks=n, first_clk=first, scoreboard=bad))
                print("FAIL", fails[-1], flush=True)
    return report(tot, fails, a)


if __name__ == "__main__":
    sys.exit(main())
