"""Campaign 2: engine 1 must not notice engine 0.

Each seed runs the real lyrebird_top twice. Runs X and Y have the same power-up memory, the same level on every input
pin except MOSI, the same frames at the same clks and the same engine 1 program, configuration and data. Only the
contents of the frames for engine 0 differ: its program, configuration, ring sizes, pushed words, EXEC words and its
run, halt, step and restart bits.

Isolation is checked on the RTL outputs, no model involved:
  - P4-P7 and P13-P15, the pins of engine 1, are identical on every clk (level and output enable);
  - every word the host pops from engine 1 is identical.
Besides, run X is compared with the golden model on every output and clk (X against Y does not notice a fault that
changes both runs in the same way).
A pair counts only if it shows something: engine 1's pins change at least 20 times, the host pops a nonzero word from
engine 1, and engine 0's own outputs differ between X and Y. Otherwise it is reported as empty and the campaign fails.
`pairs_both_engines_active` counts the pairs in which, besides, engine 0 moved its pins or returned a nonzero word in both
runs.

Not compared, because these belong to engine 0 or are shared by design: P0-P3 (engine 0's pins), IRQ_OUT (reports the
flags of both engines), and MISO outside the words popped from engine 1.
Not used, because docs/isa.md declares them shared: the IRQ flags (no IRQ instruction, no WAIT IRQ in engine 0),
chaining (RX_DEST is 0xF in both engines), overlapping rings, and pins driven by both engines.

usage: isolation.py BIN SEED_FROM SEED_TO [--steps N] [--json FILE]
"""
from __future__ import annotations

import argparse
import random
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bench import (Bench, eng_reg, DIV, PIN_IN, PIN_OUT, PIN_SET, PIN_SIDE, SHIFT, TX_BASE, TX_SIZE, RX_BASE,  # noqa: E402
                   RX_SIZE)
from campaign1 import random_word, report  # noqa: E402
from directed import BUSY  # noqa: E402
from plan import ECHO0, program  # noqa: E402
from run import lockstep, rtl_run, read_words  # noqa: E402

FAST = dict(sck_fixed=(2, 2))
MIN_TOGGLES = 20

# Engine 1: five programs that use its rings, its inputs P4-P7 and the timer, and show their timing on the pins.
# The fourth moves a word in and a word out of its rings every 6 clks, all that its DMEM slot allows; the last asks for
# more than that.
ENGINE1 = ["""
.config {{ div={div} in_base=4 out_base=4 out_count=4 set_base=13 set_count=3 }}
    set pindirs, 7
.wrap_target
    pull block
    mov isr, osr
    out pins, 4
    set pins, 5
    push block
    set pins, 2
.wrap
""", """
.config {{ div={div} in_base=4 out_base=4 out_count=4 set_base=13 set_count=3 }}
    mov osr, ~null
    out pindirs, 4
    set pindirs, 7
.wrap_target
    set pins, 1
    pull noblock
    mov x, osr
    out pins, 4
    setr tmr, 7
    wait 1 pin 0 timeout a
    set pins, 6
a:  mov isr, osr
    push noblock
    set pins, 0
.wrap
""", """
.config {{ div={div} in_base=4 out_base=13 out_count=3 autopull=true autopush=true pull_thresh=12 push_thresh=8 }}
    mov osr, ~null
    out pindirs, 3
.wrap_target
    out pins, 3
    in pins, 4
    out x, 1
    jmp !x b
    nop [3]
b:  out pins, 2
.wrap
""", """
.config {{ div=2 in_base=4 set_base=13 set_count=3 side_base=13 }}
.side_set 2
    set pindirs, 7 side 0
.wrap_target
    pull block side 1
    mov isr, osr side 0
    push block side 2
.wrap
""", """
.config {{ div=2 set_base=13 set_count=3 side_base=13 }}
.side_set 2
    set pindirs, 7 side 0
.wrap_target
    pull block side 1
    mov isr, osr side 0
    push block side 2
    push block side 3
    push block side 2
.wrap
"""]

# Engine 0 with busy pins: every pushed word goes out on P0-P3, and P0-P3 count while there is none.
PINS0 = """
.config {{ div=2 out_base=0 out_count=4 set_base=0 set_count=4 }}
    set pindirs, 15
.wrap_target
    pull noblock
    out pins, 4
    out pins, 4
    set pins, 9
    out pins, 4
    jmp x-- a
a:  mov pins, x
.wrap
"""


def word0(r: random.Random) -> int:
    """A random word for engine 0 that is neither an IRQ instruction nor a WAIT on an IRQ flag."""
    while True:
        w = random_word(r)
        if w >> 27 != 6 and not (w >> 27 == 1 and w >> 15 & 3 == 2):
            return w


def build(seed: int, variant: int, steps: int, model: bool = False) -> Bench:
    """The stimulus of run X (variant 0) or Y (variant 1). `shared` draws everything both runs have in common, `own`
    only the contents of frames for engine 0. The clks of a frame depend on its length alone, never on its bits."""
    shared = random.Random(seed ^ 0x15011)
    own = random.Random(f"engine0/{seed}/{variant}")
    b = Bench(seed, peer_ui=shared.random() < 0.5, peer_uio=True, model=model)
    b.stop_model = True
    b.idle(seed % 3)
    b.ctrl(halt=3, **FAST)

    # DMEM: engine 0's rings lie in 0-255 and engine 1's in 256-511
    b.write_dmem(0, [shared.getrandbits(32) for _ in range(512)], **FAST)
    words, cfg = program(shared.choice(ENGINE1), div=shared.choice([2, 2, 3, 5]))
    regs1 = {DIV: cfg.div_int, PIN_IN: cfg.in_base, PIN_OUT: cfg.out_base | cfg.out_count << 8,
             PIN_SET: cfg.set_base | cfg.set_count << 8, PIN_SIDE: cfg.side_base | cfg.side_count << 8,
             SHIFT: 3 | cfg.autopush << 2 | cfg.autopull << 3 | cfg.push_thresh << 8 | cfg.pull_thresh << 16,
             0x50: cfg.wrap_bottom | cfg.wrap_top << 8 | cfg.wrap_en << 16,
             TX_BASE: 256, TX_SIZE: shared.choice([5, 16, 60]), RX_BASE: 384, RX_SIZE: shared.choice([4, 9, 128])}
    b.write_imem(1, 0, words, **FAST)
    for off, val in regs1.items():
        b.write_reg(eng_reg(1, off), [val], **FAST)

    # engine 0: random words, or a program that keeps DMEM or its pins busy
    # one of the two runs gets a program that is sure to do something; the other may get random words
    sure = shared.getrandbits(1) == variant
    kind = own.choice([ECHO0, BUSY, PINS0] if sure else [None, None, None, ECHO0, BUSY, PINS0])
    fixed, ecfg = program(kind or ECHO0, div=2)
    prog0 = (fixed if kind else []) + [word0(own) for _ in range(256 - len(fixed) if kind else 256)]
    tx0, rx0 = own.choice([0, 3, 64]), own.choice([0, 3, 64, 128])
    regs0 = {DIV: 2 if kind else own.choice([1, 2, 3, 40]), PIN_IN: own.randrange(16) | own.randrange(16) << 8,
             PIN_OUT: (4 if kind else own.randint(0, 4)) << 8,
             PIN_SET: (4 if kind else own.randint(0, 4)) << 8, PIN_SIDE: 0 if kind else own.randint(0, 4) << 8,
             SHIFT: own.getrandbits(4) | own.randint(1, 32) << 8 | own.randint(1, 32) << 16,
             0x1C: own.getrandbits(5),
             0x50: ecfg.wrap_bottom | ecfg.wrap_top << 8 | 1 << 16 if kind else 0xFF00,
             TX_BASE: own.randint(0, 60), TX_SIZE: tx0, RX_BASE: own.randint(124, 128), RX_SIZE: rx0}
    b.write_imem(0, 0, prog0, **FAST)
    for off, val in regs0.items():
        b.write_reg(eng_reg(0, off), [val], **FAST)
    # Both engines find words when they start. So engine 1 does not fill its RX ring with zeros before its first data,
    # and engine 0 has returned a word or moved its pins before any random halt can stop it.
    b.tx_push(1, [shared.getrandbits(32) | 1 for _ in range(4)], **FAST)
    b.tx_push(0, [own.getrandbits(32) | 1 for _ in range(2)], **FAST)
    b.ctrl(run=3 if kind else 2 | own.getrandbits(1), **FAST)
    b.idle(100)
    b.rx_pop(0, 2, **FAST)

    for _ in range(steps):
        c = shared.random()
        sck = FAST if shared.random() < 0.6 else {}
        n = shared.randint(1, 4)
        if c < 0.26:
            b.tx_push(1, [shared.getrandbits(32) | 1 for _ in range(n)], **sck)
        elif c < 0.42:
            b.rx_pop(1, n, **sck)
        elif c < 0.66:
            b.tx_push(0, [own.getrandbits(32) for _ in range(n)], **sck)
        elif c < 0.78:
            b.rx_pop(0, n, **sck)
        elif c < 0.84:
            b.exec_(0, word0(own), **sck)
        elif c < 0.90:
            bits = own.getrandbits(4)
            b.ctrl(run=bits & 1, halt=bits >> 1 & 1, step=bits >> 2 & 1, restart=bits >> 3 & 1, **sck)
        elif c < 0.93:          # both engines start on full rings, or only engine 1 does
            b.rx_pop(1, 24, **FAST)
            b.ctrl(halt=3, **FAST)
            for e, src in ((1, shared), (0, own)):
                b.tx_push(e, [src.getrandbits(32) | 1 for _ in range(12)], **FAST)
            b.ctrl(run=2 | own.getrandbits(1), restart=own.getrandbits(1), **FAST)
        elif c < 0.95:          # engine 1 finds up to 8 words in its ring when it goes on
            b.ctrl(halt=2, **sck)
            for _ in range(shared.choice([0, 1, 2])):
                b.tx_push(1, [shared.getrandbits(32) | 1 for _ in range(4)], **sck)
            b.ctrl(run=2, restart=2 * shared.getrandbits(1), **sck)
        else:
            b.idle(shared.choice([0, 1, 2, 40, 150]))
    b.idle(100)
    return b


def compare(seed: int, x: Bench, y: Bench, ox, oy) -> dict:
    """Verdict for one pair. leak = first clk or popped word of engine 1 that differs, None if there is none."""
    # the pair is only meaningful if the frame schedule and all pins except MOSI are the same
    assert len(x.ui) == len(y.ui) and x.uio == y.uio and x.ctl == y.ctl
    assert all((p ^ q) & ~(1 << 5) == 0 for p, q in zip(x.ui, y.ui))
    pins = lambda o: (o[0] & 0x38, o[1] & 0xF0, o[2] & 0xF0)
    px, py = [pins(o) for o in ox], [pins(o) for o in oy]
    clk = next((k for k, (p, q) in enumerate(zip(px, py)) if p != q), None)
    popx, popy = ([w for f in b.frames if f.kind == "RX_POP" and f.eng == 1 for w in read_words(o, f)]
                  for b, o in ((x, ox), (y, oy)))
    toggles = sum(p != q for p, q in zip(px, px[1:]))
    e0 = lambda b, o: ([(v[1] & 15, v[2] & 15) for v in o],
                       [w for f in b.frames if f.kind == "RX_POP" and f.eng == 0 for w in read_words(o, f)])
    e0x, e0y = e0(x, ox), e0(y, oy)
    active = all(len(set(p)) > MIN_TOGGLES // 4 or any(w) for p, w in (e0x, e0y))
    empty = toggles < MIN_TOGGLES or not any(popx) or e0x == e0y
    return dict(seed=seed, leak=clk is not None or popx != popy, first_clk=clk, pops_differ=popx != popy,
                empty=empty, toggles=toggles, words=len(popx), e0_pins_differ=e0x[0] != e0y[0],
                e0_active=active and not empty)


def run_pair(binary: Path, seed: int, steps: int, model: bool = True) -> tuple[dict, int, int]:
    """With model = True run X is also compared with the golden model on every clk: X against Y alone would not notice
    a fault that changes both runs in the same way.
    Random words can make engine 0 feed RX bits to its CRC while TX bits are pending. docs/isa.md rules that out and the
    model refuses it. The lockstep compare then ends at that clk; X and Y are still compared to the end, because engine 1
    must not notice this either."""
    x, y = build(seed, 0, steps, model), build(seed, 1, steps)
    ox, oy = (rtl_run(binary, seed, b.ui, b.uio, b.ctl) for b in (x, y))
    res = compare(seed, x, y, ox, oy)
    res["lockstep_clks"] = lockstep(x.exp, ox)[0] if model else None
    res["model_clks"], res["model_stopped_at"] = len(x.exp), x.model_stopped_at
    return res, len(x.ui) + len(y.ui), len(x.frames) + len(y.frames)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bin", type=Path)
    ap.add_argument("seed_from", type=int)
    ap.add_argument("seed_to", type=int)
    ap.add_argument("--steps", type=int, default=150)
    ap.add_argument("--json", default=None)
    a = ap.parse_args()
    tot, fails = Counter(), []
    for seed in range(a.seed_from, a.seed_to):
        try:
            res, clks, frames = run_pair(a.bin, seed, a.steps)
        except Exception as err:        # a broken stimulus is a failure of the campaign, and the other seeds still run
            fails.append(dict(seed=seed, error=repr(err)))
            print("FAIL", fails[-1], flush=True)
            continue
        tot["pairs"] += 1
        tot["clks"] += clks
        tot["clks_in_lockstep"] += res["model_clks"]
        tot["pairs_model_stopped"] += res["model_stopped_at"] is not None
        tot["transactions"] += frames
        tot["engine1_pin_changes"] += res["toggles"]
        tot["engine1_words_compared"] += res["words"]
        tot["pairs_engine0_pins_differ"] += res["e0_pins_differ"]
        tot["pairs_both_engines_active"] += res["e0_active"]
        tot["pairs_empty"] += res["empty"]
        tot[f"pairs_start_slot_{seed % 3}"] += 1
        if res["leak"] or res["empty"] or res["lockstep_clks"]:
            fails.append(res)
            print("FAIL", res, flush=True)
    return report(tot, fails, a)


if __name__ == "__main__":
    sys.exit(main())
