"""Judge one submission of the invented round: the judge's test on the model, then the same pins on the RTL.

    python chip_run.py JUDGE_DIR SUBMISSION_DIR --sim REPLAY --randomness HEX

JUDGE_DIR is named after the protocol (p01 to p50) and holds judge.py, whose interface is described in wires.py.
SUBMISSION_DIR holds .pasm files and an adapter.py with

    PINS = {"SCK": 13, "SDA": 0, ...}     the logical pin of every wire on the sheet
    def setup(kit): ...                   assemble, load, configure, start. Called once.
    def transact(kit, txn): ...           carry out one exchange, return what the sheet asks for

``kit`` is the one of scripts/challenge/blind/harness.py: it reaches the chip only over the SPI host pins, and programs
cannot be loaded after setup. An "out" wire goes to P0-P7 or P13-P15, an "in" wire to P0-P12, any other to P0-P7.

Exit code 0: pass. 1: the submission failed. 3: the judge's test or the bench broke, which is not a submission.
"""
import argparse
import hashlib
import importlib.util
import random
import subprocess
import sys
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "blind"), str(HERE.parents[2] / "test" / "gl")]

import gl_shadow  # noqa: E402,F401  records the pins of every chip and notices access behind them
from harness import Bench, Fail as HarnessFail, Kit  # noqa: E402
from wires import Fail, World  # noqa: E402

ALLOWED = {"out": [*range(8), 13, 14, 15], "in": range(13)}


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def rng(randomness, part, proto):
    text = f"lyrebird-invented-payload|{randomness}|{part}|{proto}"
    return random.Random(int.from_bytes(hashlib.sha256(text.encode()).digest(), "big"))


def pin_map(world, adapter):
    pins = dict(adapter.PINS)
    if set(pins) != set(world.kind) or len(set(pins.values())) != len(pins):
        raise Fail("PINS must give every wire of the sheet its own pin")
    for n, p in pins.items():
        if p not in ALLOWED.get(world.kind[n], range(8)):
            raise Fail(f"P{p} cannot serve as {n}")
    return pins


class Coupling:
    """Joins the wires of the World to the pins of the chip, clock by clock."""

    def __init__(self, bench, world, pins):
        self.w, self.pins = world, pins
        self.outs = [(n, p) for n, p in pins.items() if world.kind[n] != "in"]
        self.last = self.peer = None
        self.dirty = True
        for n, p in pins.items():
            if p <= 12:
                bench.set_in(p, world.level(n) if world.kind[n] == "od" else 0)
        bench.devices.append(self)

    def __call__(self, bench, cycle):
        w = self.w
        w.t = cycle
        if w.error:
            raise Fail(w.error)         # stays, even if the submission swallows the exception
        chip = (bench.uo, bench.uio, bench.oe)
        due = w.next_due()
        if not self.dirty and chip == self.last and (due is None or due > cycle):
            return
        self.last = chip
        peer = dict(w.peer)
        w.step({n: bench.pin(p) if self.drives(bench, p) else None for n, p in self.outs})
        self.dirty = peer != w.peer
        for n, p in self.pins.items():
            if p <= 12:
                bench.set_in(p, w.now[n])

    @staticmethod
    def drives(bench, p):
        return p >= 13 or bench.driven(p)


def replay(sim, pins, seed):
    p = subprocess.run([sim, str(seed)], input=bytes(pins), capture_output=True)
    return p.returncode, p.stdout.decode(errors="replace").strip()


def judge(judge_dir, sub_dir, sim, randomness):
    jd = Path(judge_dir)
    j = load("judge", jd / "judge.py")
    txns = j.transactions(rng(randomness, "exchanges", jd.name))
    if len(txns) < 3 or len({repr(t) for t in txns}) < 3:
        raise RuntimeError("fewer than three different transactions")
    w = World(j, rng(randomness, "peer", jd.name))
    bench = Bench(max_clks=1 << 60)
    try:
        adapter = load("adapter", Path(sub_dir) / "adapter.py")
        Coupling(bench, w, pin_map(w, adapter))
        kit = Kit(bench, Path(sub_dir))
        adapter.setup(kit)
        bench.setup_done = bench.max_clks = bench.cycle
        bench.max_clks += j.MAX_TICKS
        bench.run(2)
        w.go_live()
        for g in j.peers(w, [dict(t) for t in txns]):
            w.add_peer(g)
        replies = []
        for k, txn in enumerate(txns):
            w.begin(k)
            replies.append(adapter.transact(kit, dict(txn)))
            w.done = k
        bench.run(j.TAIL)
    except Exception as e:
        if w.error:
            raise Fail(w.error) from e
        if isinstance(e, (Fail, HarnessFail)):
            raise Fail(str(e)) from e
        if any(Path(f.filename).resolve().is_relative_to(jd.resolve()) or Path(f.filename).name == "wires.py"
               for f in traceback.extract_tb(e.__traceback__)):
            raise                       # a peer of the judge broke
        raise Fail("exception in the submission:\n" + traceback.format_exc()) from e
    chip = bench.chip
    if chip._gl_why:
        raise Fail(f"the chip was changed behind its pins: {chip._gl_why}")
    j.check(w, [dict(t) for t in txns], replies)
    if w.error:
        raise Fail(w.error)
    pins = chip._gl_pins
    n = len(pins) // 5
    rc, text = replay(sim, pins, 1)
    if (rc, text) != (0, f"OK {n}"):
        raise Fail(f"the replay differs from the model: {text}")
    pins[5 * (n // 2) + 2] ^= 8         # the comparison must notice one wrong bit
    rc, text = replay(sim, pins, 1)
    if rc != 1 or not text.startswith(f"MISMATCH clk {n // 2}:"):
        raise RuntimeError(f"the replay accepted a wrong bit: {text}")
    return len(txns), n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("judge_dir")
    ap.add_argument("submission_dir")
    ap.add_argument("--sim", required=True)
    ap.add_argument("--randomness", required=True)
    a = ap.parse_args()
    try:
        txns, clks = judge(a.judge_dir, a.submission_dir, a.sim, a.randomness)
    except Fail as e:
        print(f"FAIL: {e}")
        return 1
    except Exception:
        traceback.print_exc()
        return 3
    print(f"PASS: {txns} exchanges, {clks} clocks, pins of the replay equal to the model on every clock")
    return 0


if __name__ == "__main__":
    sys.exit(main())
