"""Wires, peers and the clock of a protocol test. Time is counted in ticks: 60 ticks are 1 microsecond.

A test (judge.py) defines:

    WIRES = {"SCK": "in", "SDA": "od", ...}     every wire and its kind, seen from the device under test:
          "out"    only the device drives it, always, from the end of its setup to the end of the run
          "in"     only the peer drives it
          "od"     shared, with a pull-up: both sides may only pull it low or let it go
          "bidir0" / "bidir1"   driven by both sides in turn; it rests at 0 / 1 while nobody drives it
    IDLE = {"SCK": 0, ...}          level the peer drives on each "in" wire from the start
    READY = "RDY" or None           an "out" wire on which the device shows that it is ready for the next exchange
    MAX_TICKS = 900_000             limit for the whole run (never above 1_200_000)
    TAIL = 3000                     ticks to run after the last exchange
    transactions(rng) -> list[dict]     what the device's user is told, one dict per exchange (at least three, different)
    peers(w, txns) -> list of generators    everything on the other side of the wires
    check(w, txns, replies) -> None     raises Fail, or returns if all is well

Peers are generators. They wait with the helpers of World below, always through ``yield from``:

    def slave(w, txns):
        for k, txn in enumerate(txns):
            yield from w.begun(k)                       # exchange k has begun
            t = yield from w.edge("SCK", "rise", 6000)  # tick of the edge, or None after 6000 ticks without one
            if t is None:
                w.fail("exchange %d: no clock" % k)
            w.drive("SDA", 0)                           # visible on the wire from the next tick on
            yield from w.sleep(w.span(100, 120, 140))   # a time inside the allowed range
            w.release("SDA")

Random data of the peer comes from ``w.rng``; do not import random. Keep results for ``check`` in ``w.log`` (a dict).
"""


class Fail(Exception):
    """The device under test broke a requirement. The message is all that its author gets to see."""


KINDS = ("out", "in", "od", "bidir0", "bidir1")


class _Proc:
    __slots__ = ("gen", "watch", "due", "side")

    def __init__(self, gen, side):
        self.gen, self.watch, self.due, self.side = gen, None, 0, side


class World:
    def __init__(self, judge, rng, mode="random"):
        """mode: "min", "nominal", "max" or "random" decides what span() returns."""
        self.kind = dict(judge.WIRES)
        assert all(k in KINDS for k in self.kind.values()), "unknown wire kind"
        self.idle = dict(getattr(judge, "IDLE", {}))
        self.ready = judge.READY
        assert self.ready is None or self.kind[self.ready] == "out"
        self.max_ticks = judge.MAX_TICKS
        self.rng, self.mode, self.log, self.t = rng, mode, {}, 0
        self.peer = {n: self.idle.get(n, 0) if k == "in" else None for n, k in self.kind.items()}   # None: not driven
        self.now = {n: 0 for n in self.kind}
        self.dev = {n: None for n in self.kind}         # what the device drives, None if it does not
        self.trace = {n: [] for n in self.kind}         # (tick, level), from the end of the device's setup
        self.drives = {n: [] for n in self.kind}        # (tick, device's drive: 0, 1 or None)
        self.txn, self.done = -1, -1                    # exchange that was begun last / is finished
        self.live = False                               # the device's setup is over
        self.error = None
        self.procs = []

    # ---- for tests and peers ----
    def level(self, name):
        return self.now[name]

    def drive(self, name, level):
        """Drive a wire from the peer's side. On an "od" wire only 0 is possible: let go with release()."""
        k = self.kind[name]
        assert k != "out", f"{name} belongs to the device"
        assert level in (0, 1) and not (k == "od" and level), f"{name}: {level} is not possible"
        self.peer[name] = level

    def release(self, name):
        assert self.kind[name] in ("od", "bidir0", "bidir1"), f"{name} cannot be released"
        self.peer[name] = None

    def span(self, lo, nominal, hi):
        """A whole number of ticks inside an allowed range. Use it for every timing that the sheet gives as a range."""
        lo, nominal, hi = round(lo), round(nominal), round(hi)
        assert lo <= nominal <= hi
        return {"min": lo, "nominal": nominal, "max": hi}.get(self.mode) if self.mode != "random" else self.rng.randint(lo, hi)

    def fail(self, text):
        if self.error is None:
            self.error = text
        raise Fail(self.error)

    def sleep(self, ticks):
        yield ("t", self.t + max(1, round(ticks)))

    def until(self, tick):
        if tick > self.t:
            yield ("t", tick)

    def change(self, names, timeout=None):
        """Wait until one of the wires changes. Returns its name, or None after ``timeout`` ticks."""
        names = (names,) if isinstance(names, str) else tuple(names)
        return (yield ("c", names, None if timeout is None else self.t + max(1, round(timeout))))

    def edge(self, name, which="any", timeout=None):
        """Wait for the next "rise", "fall" or "any" edge. Returns its tick, or None after ``timeout`` ticks."""
        end = None if timeout is None else self.t + max(1, round(timeout))
        while True:
            left = None if end is None else end - self.t
            if left is not None and left <= 0:
                return None
            if (yield from self.change(name, left)) is None:
                return None
            if which == "any" or self.level(name) == (which == "rise"):
                return self.t

    def wait(self, name, level, timeout=None):
        """Wait until the wire has this level (returns at once if it has). Returns the tick, or None on timeout."""
        if self.level(name) == level:
            return self.t
        return (yield from self.edge(name, "rise" if level else "fall", timeout))

    def begun(self, k):
        """Wait until the user has asked for exchange k and, if there is a READY wire, the device shows ready."""
        while self.txn < k:
            yield ("c", ("*",), None)
        if self.ready:
            yield from self.wait(self.ready, 1)

    def level_at(self, name, tick):
        """Level of a wire at a tick of the past."""
        out = self.trace[name][0][1]
        for t, v in self.trace[name]:
            if t > tick:
                break
            out = v
        return out

    def edges(self, name, t0=0, t1=1 << 60):
        """(tick, new level) of all edges in t0 <= tick < t1."""
        return [e for e in self.trace[name][1:] if t0 <= e[0] < t1]

    def add_peer(self, gen):
        self.procs.append(_Proc(gen, "peer"))

    # ---- for the benches ----
    def begin(self, k):
        self.txn = k
        self._wake("*")

    def go_live(self):
        """The device's setup is over: from now on wires are recorded and rules hold."""
        self.live = True
        for n in self.kind:
            self.trace[n], self.drives[n] = [(self.t, self.now[n])], [(self.t, self.dev[n])]

    def _wake(self, name):
        for p in self.procs:
            if p.watch and name in p.watch:
                p.due, p.watch = -1, (name,)

    def _rule(self, text):
        if self.live:
            self.fail(f"at {self.t / 60:.2f} us: {text}")

    def step(self, dev):
        """One look at the wires at tick self.t. ``dev``: name -> 0, 1 or None (not driven) for all but "in" wires."""
        for n, d in dev.items():
            if d != self.dev[n]:
                self.dev[n] = d
                if self.live:
                    self.drives[n].append((self.t, d))
        for n, k in self.kind.items():
            d, p = self.dev[n], self.peer[n]
            if k == "in":
                v = p
            elif k == "out":
                if d is None:
                    self._rule(f"the device does not drive {n}")
                v = d or 0
            elif k == "od":
                if d == 1:
                    self._rule(f"the device drives {n} high, but it may only pull this wire low")
                v = 0 if d == 0 or p == 0 else 1
            else:
                if d is not None and p is not None:
                    self._rule(f"both sides drive {n}")
                v = d if d is not None else p if p is not None else int(k[-1])
            if v != self.now[n]:
                self.now[n] = v
                if self.live:
                    self.trace[n].append((self.t, v))
                self._changed(n)
        self._run()

    def _changed(self, n):
        self._wake(n)

    def _run(self):
        again = True
        while again:                                    # a process may start another one
            again = False
            for p in list(self.procs):
                if p.due is None or p.due > self.t:
                    continue
                got = p.watch[0] if p.due == -1 and p.watch else None
                p.watch = None
                try:
                    want = p.gen.send(None if got == "*" else got)
                except StopIteration:
                    self.procs.remove(p)
                    continue
                if want[0] == "t":
                    p.due = want[1]
                else:
                    p.watch, p.due = want[1], want[2]
                if p.due is not None and p.due <= self.t:
                    again = True

    def next_due(self):
        """Tick of the next timed event, or None."""
        return min((p.due for p in self.procs if p.due is not None), default=None)
