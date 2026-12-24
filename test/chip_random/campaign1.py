"""Campaign 1: random host traffic and random/echo firmware on the real lyrebird_top.

Each seed runs two families on the same RTL binary:
  family A  random IMEM, random config and rings, random host ops. Checked by lockstep only.
  family B  echo/forwarding firmware (plan.FamilyB). Checked by lockstep AND by the scoreboard below.

Lockstep: every output clk of the RTL equals the golden model (sw/lyrebird Chip).
Scoreboard (independent of the model): from the host frames and the RTL outputs only,
  - the words each engine's RX delivers, in order, equal the words the host sent in front of it (no loss,
    repeat or reorder), and every word sent is delivered by the end of the run;
  - the strobed P0-P7 bytes equal the low byte of each word engine 1 echoes.

usage: campaign1.py BIN SEED_FROM SEED_TO [--steps N] [--faultname NAME]
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from bench import Bench, eng_reg, DIV, FIFO, TX_BASE, TX_SIZE, RX_BASE, RX_SIZE, RX_DEST, G_CTRL  # noqa: E402
from plan import FamilyB, ring_layout  # noqa: E402
from run import rtl_run, lockstep, miso_bits, words_from_bits  # noqa: E402

P13 = 1 << 3   # uo_out[3]


def check_b(b: Bench, out) -> tuple[int, dict]:
    """Scoreboard for family B. Returns (mismatch count, details)."""
    exp = {0: [], 1: []}
    got = {0: [], 1: []}
    n_pop_words = Counter()
    for fr in b.frames:
        if fr.kind == "TX_PUSH":
            k = len(fr.words_in)
            if fr.aborted:
                k = max(0, (len(fr.rises) - 8 * fr.hdr_len) // 32)
            exp[fr.route] += fr.words_in[:k]
        elif fr.kind == "RX_POP":
            words = words_from_bits(miso_bits(out, fr, fr.rx_bits))
            got[fr.eng] += words
            n_pop_words[fr.eng] += len(words)
    bad = 0
    for e in (0, 1):
        if got[e] != exp[e][:len(got[e])]:
            bad += 1
        if len(got[e]) != len(exp[e]):
            bad += 1
    # strobed pin bytes: P13 rising edge samples P0-P7 (uio_out)
    strobes = []
    for k in range(1, len(out)):
        if out[k][0] & P13 and not out[k - 1][0] & P13:
            strobes.append(out[k][1] & 0xFF)
    want = [w & 0xFF for w in exp[1]]
    if strobes != want[:len(strobes)] or len(strobes) != len(want):
        bad += 1
    return bad, dict(sent=[len(exp[0]), len(exp[1])], popped=[len(got[0]), len(got[1])],
                     strobes=len(strobes))


def family_b(bin_: Path, seed: int, steps: int):
    fb = FamilyB(seed, steps=steps)
    b = fb.run()
    out = rtl_run(bin_, seed, b.ui, b.uio)
    n_lock, first = lockstep(b.exp, out)
    n_sb, info = check_b(b, out)
    return b, n_lock, first, n_sb, info


def family_a(bin_: Path, seed: int) -> tuple[Bench, int, int | None]:
    """Random firmware and random host ops (lockstep only)."""
    r = random.Random(seed ^ 0xA5A5)
    b = Bench(seed, peer_ui=r.random() < 0.5)
    b.ctrl(halt=3)
    # unwritten DMEM and IMEM are undefined (docs): the RTL's power-up state shows through, so write all of both
    b.write_dmem(0, [r.getrandbits(32) for _ in range(512)])
    for e in (0, 1):
        b.write_imem(e, 0, [r.getrandbits(32) for _ in range(256)])
    for e in (0, 1):
        b.write_reg(eng_reg(e, DIV), [r.choice([1, 2, 3, 5, 9])])
        b.write_reg(eng_reg(e, FIFO), [2])   # the depth is a build parameter (2); the model follows the register
    for idx, (base, size) in enumerate(ring_layout(r)):
        e = idx // 2
        rb, rs = (TX_BASE, TX_SIZE) if idx % 2 == 0 else (RX_BASE, RX_SIZE)
        b.write_reg(eng_reg(e, rb), [base])
        b.write_reg(eng_reg(e, rs), [size])
    b.ctrl(run=r.choice([1, 2, 3]))
    addrs = [0x0C, 0x14, 0x1C, G_CTRL] + [eng_reg(e, o) for e in (0, 1) for o in
                                         (DIV, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x54, 0x58, 0x5C, 0x60,
                                          0x64, 0x68, 0x6C, 0x70, 0x74, 0x78, 0x7C, 0x80, 0x84, 0x88)]
    waddrs = [a for a in addrs if a & 0xFF != FIFO or a < 0x100]   # FIFO depth is fixed in the chip: never write 4
    for _ in range(r.randint(40, 120)):
        c = r.random()
        ab = {"abort_at": r.randint(0, 40)} if r.random() < 0.1 else {}
        if c < 0.25:
            b.tx_push(r.choice([0, 1]), [r.getrandbits(32) for _ in range(r.randint(1, 4))], **ab)
        elif c < 0.45:
            b.rx_pop(r.choice([0, 1]), r.randint(1, 3), **ab)
        elif c < 0.55:
            b.read_reg(r.choice(addrs), r.randint(1, 2), **ab)
        elif c < 0.62:
            b.write_reg(r.choice(waddrs), [r.getrandbits(32)], **ab)
        elif c < 0.68:
            b.write_dmem(r.randint(0, 511), [r.getrandbits(32)], **ab)
        elif c < 0.72:
            b.read_dmem(r.randint(0, 511), r.randint(1, 2), **ab)
        elif c < 0.76:
            b.status()
        elif c < 0.80:
            b.ctrl(run=r.getrandbits(2), halt=r.getrandbits(2) & 1, restart=r.getrandbits(2) & 1 if r.random() < 0.3 else 0)
        elif c < 0.84:
            b.exec_(r.choice([0, 1]), r.getrandbits(32))
        else:
            b.idle(r.choice([0, 1, 3, 17, 60]))
    b.idle(30)
    out = rtl_run(bin_, seed, b.ui, b.uio)
    n, first = lockstep(b.exp, out)
    return b, n, first


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bin")
    ap.add_argument("seed_from", type=int)
    ap.add_argument("seed_to", type=int)
    ap.add_argument("--steps", type=int, default=150)
    ap.add_argument("--json", default=None)
    a = ap.parse_args()
    bin_ = Path(a.bin)
    tot = Counter()
    fails = []
    offs = Counter()
    for seed in range(a.seed_from, a.seed_to):
        b, n_lock, first, n_sb, info = family_b(bin_, seed, a.steps)
        tot["B_seeds"] += 1
        tot["B_frames"] += len(b.frames)
        tot["B_clks"] += len(b.ui)
        tot["B_lockstep_clks_bad"] += n_lock
        tot["B_scoreboard_bad"] += n_sb
        tot["B_sent_e0"] += info["sent"][0]
        tot["B_sent_e1"] += info["sent"][1]
        tot["B_popped_e0"] += info["popped"][0]
        tot["B_popped_e1"] += info["popped"][1]
        tot["B_strobes"] += info["strobes"]
        for f in b.frames:
            if f.kind == "TX_PUSH" and f.rises:
                offs[f.rises[-1] % 3] += 1
        if n_lock or n_sb:
            fails.append(dict(family="B", seed=seed, lockstep_bad=n_lock, first=first, scoreboard_bad=n_sb))
        ba, la, fa = family_a(bin_, seed)
        tot["A_seeds"] += 1
        tot["A_frames"] += len(ba.frames)
        tot["A_clks"] += len(ba.ui)
        tot["A_lockstep_clks_bad"] += la
        if la:
            fails.append(dict(family="A", seed=seed, lockstep_bad=la, first=fa))
    tot["transactions"] = tot["B_frames"] + tot["A_frames"]
    res = dict(totals=dict(tot), fails=fails[:20], n_fails=len(fails), push_end_offset_mod3=dict(offs))
    print(json.dumps(res, indent=1, sort_keys=True))
    if a.json:
        Path(a.json).write_text(json.dumps(res, indent=1, sort_keys=True))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
