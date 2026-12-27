"""Joins the wires of a test (wires.py) to the pins of the chip model. The judge's runner and the author use this file.

    python chipbench.py TEST_DIR SUBMISSION_DIR [SEED]      play one run and apply TEST_DIR/judge.py, model only

A submission is a directory with .pasm files and an adapter.py:

    PINS = {"SCK": 13, "SDA": 0, ...}     the logical pin of every wire on the sheet
    def setup(kit): ...                   assemble, load, configure, start. Called once.
    def transact(kit, txn): ...           carry out one exchange, return what the sheet asks for

``kit`` is described in harness.py: it reaches the chip only over the SPI host pins, and programs cannot be loaded after
setup. An "out" wire goes to P0-P7 or P13-P15, an "in" wire to P0-P12, any other to P0-P7. One tick is one clock.
"""
import importlib.util
import random
import sys
import traceback
from pathlib import Path

from harness import Bench, Fail as HarnessFail, Kit
from wires import Fail, World

ALLOWED = {"out": [*range(8), 13, 14, 15], "in": range(13)}


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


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


def play(judge_dir, sub_dir, exchanges, peer):
    """One run of a submission against a test. ``exchanges`` and ``peer`` are random.Random. Returns (exchanges, bench)."""
    jd = Path(judge_dir)
    j = load("judge", jd / "judge.py")
    txns = j.transactions(exchanges)
    if len(txns) < 3 or len({repr(t) for t in txns}) < 3:
        raise RuntimeError("fewer than three different transactions")
    w = World(j, peer)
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
    j.check(w, [dict(t) for t in txns], replies)
    if w.error:
        raise Fail(w.error)
    return len(txns), bench


if __name__ == "__main__":
    seed = sys.argv[3] if len(sys.argv) > 3 else "0"
    try:
        n, bench = play(sys.argv[1], sys.argv[2], random.Random("txn" + seed), random.Random("peer" + seed))
    except Fail as e:
        sys.exit(f"FAIL: {e}")
    print(f"PASS: {n} exchanges, {bench.cycle} clocks")
