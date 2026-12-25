"""Runs a judge against a device written in Python (reference.py). This is all that inventors and readers get.

A reference device defines:

    def setup(d): ...                    optional; drive the "out" wires to their idle levels here
    def transact(d, txn, k): ...         a generator: carries out exchange k, returns what the user gets back
    FAULTS = {"name": "words that the judge's complaint must contain", ...}      planted faults

``d`` offers drive, release, level, span, sleep, until, edge, change, wait and t as the peer's World does, seen from the
device's side: d sees each wire 3 ticks late, as a real device would. d.fault is the name of the planted fault to
commit, or None. d.spawn(generator) runs something beside the exchange. d.mem is a dict that lasts for the whole run.
On an "od" wire the device calls d.drive(name, 0) and d.release(name). An "out" wire can never be released.
"""
import random

from wires import Fail, World, _Proc

LAG = 3


class Device:
    def __init__(self, w, mode, rng, fault):
        self.w, self.mode, self.rng, self.fault, self.mem = w, mode, rng, fault, {}
        self.out = {n: 0 if k == "out" else None for n, k in w.kind.items() if k != "in"}
        self.seen = dict(w.now)
        self.late = []                  # (tick, name, level) still on the way to the device
        self.procs = []

    t = property(lambda s: s.w.t)
    level = lambda s, name: s.seen[name]

    def drive(self, name, level):
        assert name in self.out and level in (0, 1), f"the device cannot drive {name} to {level}"
        self.out[name] = level

    def release(self, name):
        assert self.w.kind[name] in ("od", "bidir0", "bidir1"), f"the device cannot release {name}"
        self.out[name] = None

    def spawn(self, gen):
        self.procs.append(_Proc(gen, "dev"))

    span, sleep, until, change, edge, wait = (World.span, World.sleep, World.until, World.change, World.edge, World.wait)
    _wake, _run, next_due = World._wake, World._run, World.next_due


def run(judge, device, seed, mode="random", fault=None):
    """Returns the World after a complete run. Raises Fail if the judge refuses the device."""
    txns = judge.transactions(random.Random(f"txn{seed}"))
    if len(txns) < 3 or len({repr(t) for t in txns}) < 3:
        raise RuntimeError("fewer than three different transactions")
    if judge.MAX_TICKS > 1_200_000:
        raise RuntimeError("MAX_TICKS is above 1_200_000")
    w = World(judge, random.Random(f"peer{seed}"), mode)
    d = Device(w, mode, random.Random(f"dev{seed}"), fault)
    if hasattr(device, "setup"):
        device.setup(d)
    replies, finished = [], []

    def user():
        yield from d.sleep(600)
        for k, txn in enumerate(txns):
            w.begin(k)
            replies.append((yield from device.transact(d, dict(txn), k)))
            w.done = k
            yield from d.sleep(d.rng.randint(300, 3000))    # the user's computer is slow and irregular
        yield from d.sleep(judge.TAIL)
        finished.append(1)

    w._changed = lambda n: (World._changed(w, n), d.late.append((w.t + LAG, n, w.now[n])))
    w.step(d.out)
    w.t += 1
    w.step(d.out)
    d.seen = dict(w.now)
    w.go_live()
    for g in judge.peers(w, [dict(t) for t in txns]):
        w.add_peer(g)
    d.spawn(user())
    while True:
        before = (dict(d.out), dict(w.peer))
        w.step(d.out)
        while d.late and d.late[0][0] <= w.t:
            _, n, v = d.late.pop(0)
            d.seen[n] = v
            d._wake(n)
        d._run()
        if w.error:
            raise Fail(w.error)
        if w.t > judge.MAX_TICKS:
            w.fail(f"not finished after {judge.MAX_TICKS} ticks")
        if finished:
            break
        if (d.out, w.peer) != before:
            w.t += 1
            continue
        nxt = [x for x in (w.next_due(), d.next_due(), d.late[0][0] if d.late else None) if x is not None]
        w.t = max(w.t + 1, min(nxt)) if nxt else judge.MAX_TICKS + 1
    judge.check(w, [dict(t) for t in txns], replies)
    if w.error:
        raise Fail(w.error)
    return w
