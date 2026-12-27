"""Directed cases for corners that random traffic rarely reaches. All of them also run in lockstep with the model.

  dmem   bursts across the 511/512 boundary, addresses above 511, ends of DMEM. Expected data: a plain array indexed
         with address mod 512 (docs/host.md).
  pc     a program that writes its own address to P0-P7, for pc 255 to 0 and for the extremes of .wrap. Expected
         trace: next_pc below, written from docs/isa.md.
  busy   both engines ask for more DMEM accesses than their slots allow while the host pops: every word pushed must
         come back three times (the word, then two zeros), in order.
  same   host pushes, host pops, IRQ set and clear, WAIT timeouts and RESYNC edges moved clk by clk against two
         running engines, so that pairs of them fall into the same clk. Lockstep only. The program counts how often
         each pair occurred and fails if one never did.

  step   a halted engine is stepped, then restarted and stepped by one command: that step must run address 0.
  change words are pushed and, 0 to 200 clks later, the host empties the engines with the procedure of docs/host.md
         ("Emptying an engine before a change") and chains, unchains or reloads. No word may be lost or go elsewhere.
  early  the same changes without that procedure: a word goes to the new destination, or a restart discards it, as
         docs/host.md says, and nothing else happens. The program fails if no seed showed either.

usage: directed.py BIN [--seeds N] [--trials N] [--json FILE]
"""
from __future__ import annotations

import argparse
import copy
import random
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bench import Bench, eng_reg, DIV, PIN_SET, G_IRQ_FLAGS, TX_BASE, TX_SIZE, RX_BASE, RX_SIZE, RX_DEST  # noqa: E402
from campaign1 import Case, check_b, report, tally, verdict  # noqa: E402
from plan import FamilyB, program  # noqa: E402
from run import read_words  # noqa: E402

from lyrebird.isa import Cond, Instr, Op, SetDst, WaitSrc, encode  # noqa: E402
from lyrebird.regmap import config_words  # noqa: E402

FAST = dict(sck_fixed=(2, 2))
WRAP = 0x50


# ---------------------------------------------------------------------------------------------------------- dmem
def case_dmem(seed: int) -> Case:
    r = random.Random(seed)
    b = Bench(seed)
    b.idle(seed % 3)
    b.ctrl(halt=3)
    mem = [0] * 512
    reads = []

    def write(a: int, n: int) -> None:
        words = [r.getrandbits(32) for _ in range(n)]
        b.write_dmem(a, words, **(FAST if n > 9 else {}))
        for i, w in enumerate(words):
            mem[(a + i) % 512] = w

    def read(a: int, n: int) -> None:
        fr = b.read_dmem(a, n, **(FAST if n > 9 else {}))
        reads.append((fr, [mem[(a + i) % 512] for i in range(n)]))

    write(r.randrange(512), 512)                # the burst passes 511 and goes on at 0
    edge = [0, 1, 255, 256, 508, 509, 510, 511, 512, 513, 600, 1020, 1023, 1024, 0x7FFF, 0xFFFE, 0xFFFF]
    for _ in range(60):
        (write if r.random() < 0.5 else read)(r.choice(edge), r.randint(1, 8))
    read(r.randrange(512), 512)
    b.idle(20)

    def check(out):
        return (sum(read_words(out, fr) != want for fr, want in reads),
                dict(dmem_words_checked=sum(len(w) for _, w in reads)))
    return Case("dmem", seed, b, check)


# ------------------------------------------------------------------------------------------------------------ pc
def next_pc(pc: int, wrap: tuple[int, int] | None, jumps: dict[int, int]) -> int:
    """A taken jump wins; else pc == wrap_top goes to wrap_bottom; else pc + 1 mod 256."""
    if pc in jumps:
        return jumps[pc]
    if wrap and pc == wrap[1]:
        return wrap[0]
    return (pc + 1) % 256


def changes(vals) -> list[int]:
    res = []
    for v in vals:
        if not res or v != res[-1]:
            res.append(v)
    return res


# (start pc, (wrap_bottom, wrap_top) or None, {address: taken jump target}, addresses of jumps not taken, stall address)
PC_CASES = [
    (250, None, {}, [], None),                  # 255 goes to 0
    (0, (0, 255), {}, [], None),                # top 255, bottom 0: a full pass
    (240, (17, 255), {}, [], None),
    (120, (128, 127), {}, [], None),            # top 127, bottom 128: equal to pc + 1
    (70, (77, 77), {}, [], None),               # one-instruction loop
    (30, (200, 40), {}, [], None),              # bottom above top: runs on from 200 through 255 to 40
    (0, (255, 0), {}, [], None),
    (5, (3, 12), {12: 100}, [], None),          # taken jump at the top wins
    (5, (3, 12), {}, [12], None),               # untaken jump at the top wraps
    (250, None, {255: 128}, [], None),
    (250, (9, 255), {}, [255], None),
    (5, (3, 12), {}, [], 12),                   # an instruction that waits at the top wraps when it finishes
    (250, None, {}, [], 255),
    (5, (3, 12), {20: 12}, [], None),           # 20 is never reached
    (15, (3, 12), {20: 12}, [], None),          # enters the top by a jump
]


def case_pc(idx: int) -> Case:
    start, wrap, jumps, untaken, stall = PC_CASES[idx]
    b = Bench(idx)
    b.idle(idx % 3)
    b.ctrl(halt=3, **FAST)
    words = [encode(Instr(Op.SET, args=dict(dst=SetDst.PINS, imm=a))) for a in range(256)]
    for a, t in jumps.items():
        words[a] = encode(Instr(Op.JMP, args=dict(cond=Cond.ALWAYS, target=t)))
    for a in untaken:
        words[a] = encode(Instr(Op.JMP, args=dict(cond=Cond.X_NE_Y, target=60)))     # X = Y = 0 after reset
    if stall is not None:
        words[stall] = encode(Instr(Op.WAIT, args=dict(pol=1, src=WaitSrc.GPIO, idx=8, timeout_en=0, alt=0)))
    b.write_imem(0, 0, words, **FAST)
    b.write_reg(eng_reg(0, PIN_SET), [8 << 8], **FAST)
    b.write_reg(eng_reg(0, DIV), [2], **FAST)
    if wrap:
        b.write_reg(eng_reg(0, WRAP), [wrap[0] | wrap[1] << 8 | 1 << 16], **FAST)
    b.exec_(0, encode(Instr(Op.SET, args=dict(dst=SetDst.PINDIRS, imm=255))), **FAST)
    b.idle(12)
    b.exec_(0, encode(Instr(Op.JMP, args=dict(cond=Cond.ALWAYS, target=start))), **FAST)
    b.idle(12)
    b.ctrl(run=1, **FAST)
    t0 = b.frames[-1].rises[-1]
    b.idle(400)
    t1 = b.now
    if stall is not None:
        b.ui_hold = 1
    b.idle(700)

    silent = set(jumps) | set(untaken) | ({stall} if stall is not None else set())
    path, pc = [], start
    for _ in range(300):
        path.append(pc)
        pc = next_pc(pc, wrap, jumps)

    def check(out):
        bad = 0
        seen = [o[1] for o in out[t0:]]
        want = changes([0] + [a for a in path if a not in silent])
        got = changes(seen)
        n = min(len(got), len(want))
        # at 2 clks per instruction the 400 + 700 clks cover all 300 steps when nothing waits
        if stall is None:
            bad += got[:len(want)] != want
        else:
            before = changes([0] + [a for a in path[:path.index(stall)] if a not in silent])
            bad += changes([o[1] for o in out[t0:t1]]) != before
            bad += got[:n] != want[:n] or n < len(before) + 100
        return bad, dict(pc_steps_checked=n)
    return Case("pc", idx, b, check)


# ---------------------------------------------------------------------------------------------------------- busy
# 4 DMEM accesses per 10 clks; an engine has a slot every 3 clks. PUSH leaves ISR at 0.
BUSY = """
.config {{ div={div} }}
.wrap_target
    pull block
    mov isr, osr
    push block
    push block
    push block
.wrap
"""


# the same loop with its state on two pins, so that lockstep sees in which order the slots served RX and TX
BUSY_PINS = """
.config {{ div={div} set_base={pin} set_count=2 side_base={pin} }}
.side_set 2
    set pindirs, 3 side 0
.wrap_target
    pull block side 1
    mov isr, osr side 0
    push block side 2
    push block side 3
    push block side 2
.wrap
"""


def case_busy(seed: int, rounds: int = 5) -> Case:
    r = random.Random(seed)
    b = Bench(seed)
    b.idle(seed % 3)
    b.ctrl(halt=3, **FAST)
    for e, tx, rx in ((0, 0, 60), (1, 260, 320)):       # engine 1's RX ring ends at 512
        words, cfg = program(BUSY_PINS, div=2, pin=4 * e)
        b.write_imem(e, 0, words, **FAST)
        for off, val in [*config_words(cfg), (TX_BASE, tx), (TX_SIZE, 60), (RX_BASE, rx), (RX_SIZE, 192)]:
            b.write_reg(eng_reg(e, off), [val], **FAST)
    want, pops = {0: [], 1: []}, []
    for _ in range(rounds):
        b.ctrl(halt=3, **FAST)
        for e in (0, 1):
            sent = [r.getrandbits(32) for _ in range(60)]
            b.tx_push(e, sent, **FAST)
            for w in sent:
                want[e] += [w, 0, 0]
        b.idle(r.randrange(3))
        b.ctrl(run=3, **FAST)
        e = r.randrange(2)
        for eng, n in ((e, 9), (1 - e, 9), (e, 171), (1 - e, 171)):
            pops.append(b.rx_pop(eng, n, **FAST))
    b.idle(20)

    def check(out):
        got = {0: [], 1: []}
        for fr in pops:
            got[fr.eng] += read_words(out, fr)
        return sum(got[e] != want[e] for e in (0, 1)), dict(busy_words_checked=len(want[0]) + len(want[1]))
    return Case("busy", seed, b, check)


# ---------------------------------------------------------------------------------------------------------- step
def case_step(seed: int, rounds: int = 25) -> Case:
    """A halted engine is stepped a few times, then restarted and stepped by one CTRL command. docs/host.md: the restart
    comes first, so that step runs address 0 and not the instruction the engine stood at."""
    r = random.Random(seed ^ 0x57E9)
    b = Bench(seed)
    b.idle(seed % 3)
    b.ctrl(halt=3, **FAST)
    vals = r.sample(range(256), 32)
    ins = [encode(Instr(Op.SET, args=dict(dst=SetDst.PINS, imm=v))) for v in vals]
    b.write_imem(0, 0, ins, **FAST)
    b.write_reg(eng_reg(0, PIN_SET), [8 << 8], **FAST)
    b.exec_(0, encode(Instr(Op.SET, args=dict(dst=SetDst.PINDIRS, imm=255))), **FAST)
    pc, marks = 0, []
    for _ in range(rounds):
        for _ in range(r.randint(1, 8)):
            if pc == 31:
                break
            b.ctrl(step=1, **FAST)
            b.idle(12)
            marks.append((b.now - 1, vals[pc]))
            pc += 1
        b.ctrl(step=1, restart=1, **FAST)
        b.idle(12)
        marks.append((b.now - 1, vals[0]))
        pc = 1
    return Case("step", seed, b, lambda out: (sum(out[k][1] != v for k, v in marks), dict(steps_checked=len(marks))))


# ---------------------------------------------------------------------------------------------------------- same
SAME0 = """
.config {{ div={div} in_base=8 out_base=0 out_count=8 set_base=0 set_count=8 }}
    cfg coder_rx mode=nrz en
    cfg resync max_corr=1
    set pindirs, 255
    set x, 65535
.wrap_target
    setr tmr, 5
    wait 1 irq 1 timeout a
    nop
a:  irq set 2
    mov isr, x
    push noblock
    jmp x-- b
b:  pull noblock
    irq clear 2
    setr tmr, 3
    wait 1 pin 0 timeout c
    nop
c:  out pins, 8
.wrap
"""
SAME1 = """
.config {{ div=3 in_base=8 set_base=13 set_count=3 }}
    set pindirs, 7
.wrap_target
    irq set 1
    set pins, 5
    irq clear 2
    pull noblock
    irq set 3
    setr tmr, 4
    wait 1 irq 2 timeout a
    nop
a:  mov isr, osr
    push noblock
    set pins, 2
.wrap
"""
NEEDED = [("host_push", "pull"), ("host_pop", "push"), ("host_irq_clear", "irq_set"), ("irq_clear", "irq_set"),
          ("host_push", "timeout"), ("host_pop", "timeout"), ("irq_set", "timeout"), ("host_push", "resync"),
          ("host_pop", "resync"), ("irq_set", "resync"), ("resync", "tick_due"), ("pull", "resync")]


class Events:
    """Names the events of each model clk from the model state before and after it, and counts pairs. Counting only:
    it has no part in the verdict."""

    def __init__(self, chip, engines=(0, 1)):
        self.engines = engines
        self.pairs: Counter = Counter()
        self.last: set[str] = set()     # events of the latest clk
        self.prev = self.view(chip)

    def view(self, chip):
        return chip.irq_flags, [(tuple(e.tx_fifo), tuple(e.rx_fifo), e.pc, e.imem[e.pc], e.line.rs_prev,
                                 e.divider.acc + 256 >= e.divider.period)
                                for e in (chip.engines[k] for k in self.engines)]

    @staticmethod
    def moved(old, new) -> tuple[bool, bool]:
        """(word added, word removed) for a FIFO whose words differ from each other."""
        out = bool(old) and (not new or new[0] != old[0])
        return len(new) - len(old) + out > 0, out

    def __call__(self, chip) -> None:
        flags0, eng0 = self.prev
        flags1, eng1 = now = self.view(chip)
        ev = set()
        sets = clrs = 0
        for e, old, new in zip([chip.engines[k] for k in self.engines], eng0, eng1):
            pushed, pulled = self.moved(old[0], new[0])
            wrote, popped = self.moved(old[1], new[1])
            sets, clrs = sets | e.irq_set, clrs | e.irq_clr
            names = (("host_push", pushed), ("pull", pulled), ("push", wrote), ("host_pop", popped))
            ev |= {n for n, hit in names if hit}
            if old[3] >> 27 == Op.WAIT and old[3] >> 9 & 1 and new[2] == old[3] & 0xFF:
                ev.add("timeout")
            if e.running and new[4] != old[4] and e.resync_imm & 15 and e.line.rx_en and not e.line.tx_en:
                ev.add("resync")
                if old[5]:
                    ev.add("tick_due")
        if sets:
            ev.add("irq_set")
        if clrs:
            ev.add("irq_clear")
        if (flags0 | sets) & ~clrs & ~flags1:
            ev.add("host_irq_clear")
        for a, b in NEEDED:
            if a in ev and b in ev:
                self.pairs[f"{a}+{b}"] += 1
        self.prev, self.last = now, ev


def aim(b: Bench, trials: int) -> None:
    """Place the clk in which a host frame takes effect on an event of engine 0 (which runs slowly here). A copy of the
    model run ahead gives the clk of the event; the frame is moved over 11 clks around it."""
    r = b.rng
    goals = [("pull", 0), ("push", 1), ("irq_set", 2), ("timeout", 0), ("timeout", 1)]
    for i in range(trials):
        event, host = goals[i % len(goals)]
        bits = 48 if host == 0 else 56
        first = 20 + bits * 4
        while True:
            if event == "pull" and not b.chip.engines[0].tx_fifo:
                b.tx_push(0, [r.getrandbits(32)], **FAST)   # a word must wait, so that the pull and the push both act
                b.idle(5)
                continue
            if event == "push" and len(b.chip.engines[0].rx_fifo) == 2:
                b.rx_pop(0, 1, **FAST)                      # a push into a full FIFO is dropped
                b.idle(5)
                continue
            ahead = copy.deepcopy(b.chip)
            look, t = Events(ahead, engines=(0,)), 0
            while t < first or event not in look.last:
                ahead.step(64 | b.ui_hold, 0)
                look(ahead)
                t += 1
                if t < first and event in look.last:
                    break
                if t > 20000:
                    raise RuntimeError(f"aim: no {event}")
            if t >= first:
                break
            b.idle(t + 1)       # too soon for a frame: wait until it is over and look again
        b.idle(t - (4 + 4 * (bits - 1)) - 8 + i // len(goals) % 11)
        if host == 0:
            b.tx_push(0, [r.getrandbits(32)], lead=2, **FAST)
        elif host == 1:
            b.rx_pop(0, 1, lead=2, **FAST)
        else:
            b.write_reg(G_IRQ_FLAGS, [0xFF], lead=2, **FAST)


def case_same(seed: int, trials: int) -> Case:
    """Even seeds: fast engines and a steady stream of frames. Odd seeds: frames aimed at events of engine 0."""
    aimed = seed % 2 == 1
    r = random.Random(seed)
    b = Bench(seed)
    b.idle(seed % 3)
    b.ctrl(halt=3, **FAST)
    for e, src in ((0, SAME0), (1, SAME1)):
        words, cfg = program(src, div=61 if aimed else 2)
        b.write_imem(e, 0, words, **FAST)
        for off, val in config_words(cfg):
            b.write_reg(eng_reg(e, off), [val], **FAST)
    b.ctrl(run=3, **FAST)
    ev = Events(b.chip)
    b.probe = ev
    b.toggle_p = 0.0 if aimed else 0.06
    if aimed:
        aim(b, trials // 3)
        trials = 0
    for i in range(trials):
        kind = i % 3
        if kind == 0:
            b.tx_push(r.choice([0, 0, 1]), [r.getrandbits(32)], **FAST)
        elif kind == 1:
            b.rx_pop(r.choice([0, 0, 1]), 1, **FAST)
        else:
            b.write_reg(G_IRQ_FLAGS, [0xFF], **FAST)
        b.idle(i // 3 % 61)
    b.probe = None
    b.idle(20)
    return Case("same", seed, b, None, {f"{x}+{y}": ev.pairs[f"{x}+{y}"] for x, y in NEEDED})


# ------------------------------------------------------------------------------------------------------ change, early
def case_change(seed: int, rounds: int = 6) -> Case:
    r = random.Random(seed)
    # slow engines too, so that words are still inside when the host wants to change something
    fb = FamilyB(seed ^ 0xC4A, abort_p=0, div={e: r.choice([2, 5, 61, 200]) for e in (0, 1)})
    fb.setup()
    for _ in range(rounds):
        for e in fb.rng.sample((0, 1), 2):
            space = fb.direct_space() if fb.chain and e == 1 else fb.tx_space(e)
            if space > 0:
                fb.push(e, fb.rng.randint(1, min(space, 4)))
        fb.b.idle(fb.rng.randint(0, 200))
        if fb.rng.random() < 0.6:
            fb.set_chain(not fb.chain)
        else:
            fb.reload_e1()
    fb.settle_all()
    fb.b.idle(20)
    return Case("change", seed, fb.b, lambda out: check_b(fb, out), dict(drains=fb.drains, drain_retries=fb.drain_rounds))


def case_early(seed: int) -> Case:
    """Even seeds set RX_DEST, odd seeds restart, while the engine still holds some of four words."""
    e = seed % 2
    fb = FamilyB(seed ^ 0xEA2, abort_p=0, layout=[(0, 8), (8, 8), (16, 8), (24, 9)], div={0: 200, 1: 200}, fixed_sck=(2, 2))
    fb.setup()
    b = fb.b
    sent = fb.push(e, 4).words_in
    b.idle(fb.rng.randint(0, 20 * fb.div[e]))
    b.ctrl(halt=1 << e, **FAST)
    if e == 0:
        b.write_reg(eng_reg(0, RX_DEST), [1], **FAST)
        b.ctrl(run=1, **FAST)
        later = []
    else:
        b.ctrl(restart=2, **FAST)
        b.ctrl(run=2, **FAST)
        later = fb.push(1, 2).words_in
    b.idle(12000)       # more than all words need
    fb.pop_all(0)
    fb.pop_all(1)
    b.idle(20)

    def check(out) -> tuple[int, dict]:
        got = [[w for f in b.frames if f.kind == "RX_POP" and f.eng == k for w in read_words(out, f)] for k in (0, 1)]
        if e == 0:      # the first words came back from engine 0, all others went on to engine 1
            return got[0] + got[1] != sent, dict(early_words_to_new_destination=len(got[1]))
        kept = len(got[1]) - len(later)     # the first words came back, the others are lost, the new ones are not hurt
        return kept < 0 or got[1] != sent[:kept] + later or got[0] != [], dict(early_words_lost=4 - kept)
    return Case("early", seed, b, check)


def cases(seeds: int, trials: int, first: int = 0):
    for s in range(first, first + seeds):
        yield case_dmem(s)
        yield case_busy(s)
        yield case_step(s)
        yield case_change(s)
        yield case_early(s)
    for i in range(len(PC_CASES)):
        yield case_pc(i)
    for s in range(first, first + seeds):
        yield case_same(s, trials)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bin", type=Path)
    ap.add_argument("--seeds", type=int, default=10)
    ap.add_argument("--first", type=int, default=0, help="first seed")
    ap.add_argument("--trials", type=int, default=400)
    ap.add_argument("--json", default=None)
    a = ap.parse_args()
    tot, fails = Counter(), []
    for case in cases(a.seeds, a.trials, a.first):
        n, first, bad, info = verdict(a.bin, case)
        tally(tot, case, info)
        if n or bad:
            fails.append(dict(case=case.name, seed=case.seed, lockstep_clks=n, first_clk=first, scoreboard=bad))
            print("FAIL", fails[-1], flush=True)
    for x, y in NEEDED:
        if not tot[f"{x}+{y}"]:
            fails.append(dict(case="same", never_in_one_clk=f"{x}+{y}"))
    for x in ("early_words_to_new_destination", "early_words_lost"):
        if a.seeds > 1 and not tot[x]:
            fails.append(dict(case="early", never=x))
    return report(tot, fails, a)


if __name__ == "__main__":
    sys.exit(main())
