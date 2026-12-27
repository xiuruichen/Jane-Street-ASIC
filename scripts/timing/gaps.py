"""Minimum and maximum time between consecutive pin events on the graph of ``pinmodel.Explorer``.

For a set of pins, ``analyse`` returns for every pair (event A, next event B) three bounds, in clks:
  full    any host, any outside signal;
  calm    undisturbed: the host is never late (no wait for a FIFO word or for FIFO room lasts a tick) and no RESYNC edge
          moves the tick grid;
and for every wait or outside event R that can be the last one before B:
  tail    the time from the end of R to B, without a later RESYNC edge in the maximum.
A bound of None means that no maximum exists; ``why`` then names the reasons.
"""
from __future__ import annotations

import heapq
from dataclasses import dataclass, field

from pinmodel import EARLY, NONE, Edge, Explorer

ANY = 0xFFFF


@dataclass
class Bound:
    lo: int | None = None          # in 1/256 clk
    hi: int | None = 0
    why: frozenset = NONE

    def add(self, lo: int, hi: int | None, why: frozenset) -> None:
        self.lo = lo if self.lo is None else min(self.lo, lo)
        if hi is None:
            self.hi = None
            self.why |= why
        elif self.hi is not None:
            self.hi = max(self.hi, hi)

    def clks(self, slack: int = 0) -> tuple[int, int | None]:
        return max(0, (self.lo >> 8) - slack), None if self.hi is None else -(-self.hi >> 8)


@dataclass
class Result:
    mask: int
    slack: int
    full: dict = field(default_factory=dict)      # (A, B) -> Bound
    calm: dict = field(default_factory=dict)
    tail: dict = field(default_factory=dict)      # (R, B) -> Bound
    causes: dict = field(default_factory=dict)    # R -> cause


class _View:
    """Event-free subgraph of one view: strongly connected components in topological order and the reasons of cycles."""

    def __init__(self, ex: Explorer, out: list[list[Edge]], mask: int, calm: bool, stop_at_anchor: bool = False):
        self.calm, self.mask = calm, mask
        n = len(ex.nodes)
        self.out = [[e for e in es if not (calm and e.host)] for es in out] if calm else out
        self.go = [[e for e in es if not e.must & mask and not (stop_at_anchor and e.anchor)] for es in self.out]
        comp = [-1] * n
        low, num = [0] * n, [0] * n
        stack, on, cnt, ncomp = [], [False] * n, 0, 0
        go = self.go
        for r in range(n):
            if num[r]:
                continue
            cnt += 1
            num[r] = low[r] = cnt
            stack.append(r)
            on[r] = True
            work = [(r, iter(go[r]))]
            while work:
                v, it = work[-1]
                for e in it:
                    w = e.dst
                    if not num[w]:
                        cnt += 1
                        num[w] = low[w] = cnt
                        stack.append(w)
                        on[w] = True
                        work.append((w, iter(go[w])))
                        break
                    if on[w] and num[w] < low[v]:
                        low[v] = num[w]
                else:
                    work.pop()
                    if work and low[v] < low[work[-1][0]]:
                        low[work[-1][0]] = low[v]
                    if low[v] == num[v]:
                        while True:
                            w = stack.pop()
                            on[w] = False
                            comp[w] = ncomp
                            if w == v:
                                break
                        ncomp += 1
        self.comp = comp            # components are numbered in reverse topological order
        size = [0] * ncomp
        for c in comp:
            size[c] += 1
        self.loop: dict[int, frozenset] = {}
        for v in range(n):
            c = comp[v]
            for e in go[v]:
                if comp[e.dst] == c:
                    self.loop.setdefault(c, NONE)
        for v in range(n):
            if comp[v] in self.loop:
                w = self.loop[comp[v]]
                for e in self.out[v]:
                    w |= e.why
                    if e.may & mask and not e.must & mask:
                        w |= {"data"}
                self.loop[comp[v]] = w

    def spread(self, seeds: list[tuple[int, int, int | None, frozenset]], tail: bool = False):
        """(lo, hi, why) for every node reached from the seeds (node, lo, hi, why) without passing an event."""
        lo: dict[int, int] = {}
        hi: dict[int, int | None] = {}
        why: dict[int, frozenset] = {}
        heap = []
        for v, a, b, w in seeds:
            if v not in lo or a < lo[v]:
                lo[v] = a
                heap.append((a, v))
            self._up(hi, why, v, b, w)
        heapq.heapify(heap)
        go, calm, comp, loop = self.go, self.calm, self.comp, self.loop
        while heap:
            d, v = heapq.heappop(heap)
            if d > lo[v]:
                continue
            for e in go[v]:
                nd = d + (e.clo if calm else e.lo)
                if e.dst not in lo or nd < lo[e.dst]:
                    lo[e.dst] = nd
                    heapq.heappush(heap, (nd, e.dst))
        order = sorted(lo, key=lambda v: -comp[v])
        k = 0
        while k < len(order):
            c = comp[order[k]]
            j = k
            while j < len(order) and comp[order[j]] == c:
                j += 1
            part = order[k:j]
            if c in loop:
                w = loop[c]
                for v in part:
                    w |= why.get(v, NONE)
                for v in part:
                    hi[v], why[v] = None, w
            for v in part:
                for e in go[v]:
                    if comp[e.dst] != c:
                        b, w = self.add_hi(hi[v], why[v], e, calm or tail)
                        self._up(hi, why, e.dst, b, w)
            k = j
        return lo, hi, why

    @staticmethod
    def _up(hi, why, v, b, w):
        if v not in hi:
            hi[v], why[v] = b, w
        else:
            hi[v] = None if b is None or hi[v] is None else max(hi[v], b)
            why[v] = why[v] | w

    @staticmethod
    def add_hi(h, w, e: Edge, calm: bool):
        eh = e.chi if calm else e.hi
        if eh is None:
            return None, w | (frozenset(e.inf.split()) if not calm else frozenset(e.inf.split()) - {"resync"})
        return (None if h is None else h + eh), w


def event_pins(ex: Explorer) -> int:
    m = 0
    for e in ex.edges:
        m |= e.must | e.may
    return m


def adjacency(ex: Explorer) -> list[list[Edge]]:
    out: list[list[Edge]] = [[] for _ in ex.nodes]
    for e in ex.edges:
        out[e.src].append(e)
    return out


def analyse(ex: Explorer, mask: int = ANY, out: list[list[Edge]] | None = None) -> Result:
    out = adjacency(ex) if out is None else out
    res = Result(mask, ex.slack)
    by_label: dict[int, list[Edge]] = {}
    anchors: dict[int, list[Edge]] = {}
    for e in ex.edges:
        if (e.must | e.may) & mask:
            by_label.setdefault(e.label, []).append(e)
        if e.anchor:
            anchors.setdefault(e.label % EARLY, []).append(e)
    for calm, table in ((False, res.full), (True, res.calm)):
        view = _View(ex, out, mask, calm)
        for a, es in by_label.items():
            seeds = []
            for e in es:
                if calm and e.host:
                    # the wait of this very instruction begins behind its side-set event: no undisturbed way on
                    continue
                h, w = view.add_hi(0, NONE, e, calm)
                seeds.append((e.dst, e.clo if calm else e.lo, h, w))
            lo, hi, why = view.spread(seeds)
            for v, d in lo.items():
                for e in out[v]:        # a side-set event counts although the host wait behind it does not
                    if (e.must | e.may) & mask:
                        table.setdefault((a, e.label), Bound()).add(d, hi[v], why[v])
    view = _View(ex, out, mask, False, stop_at_anchor=True)
    for r, es in anchors.items():
        res.causes[r] = es[0].anchor
        seeds = []
        for e in es:
            if (e.must | e.may) & mask:
                res.tail.setdefault((r, e.label), Bound()).add(0, 0, NONE)
            if not e.must & mask:
                h, w = view.add_hi(0, NONE, e, True)
                seeds.append((e.dst, e.lo, h, w))
        lo, hi, why = view.spread(seeds, tail=True)
        for v, d in lo.items():
            for e in view.out[v]:
                if (e.must | e.may) & mask and not e.anchor:
                    res.tail.setdefault((r, e.label), Bound()).add(d, hi[v], why[v])
    return res


# -- classes ------------------------------------------------------------------------------------------------------------------
CLASSES = ("fixed", "bounded", "anchored", "data", "host", "unknown")


def classify(b: Bound, slack: int, tails_ok: bool) -> str:
    """Class of one gap. ``tails_ok``: every last wait before the closing event has a finite tail."""
    if b.hi is not None:
        lo, hi = b.clks(slack)
        return "fixed" if b.lo == b.hi else "bounded"
    if b.why & {"limit", "unknown"}:
        return "unknown"
    if b.why & {"host", "irq"}:
        return "host"
    if b.why & {"external", "resync"} and tails_ok:
        return "anchored"
    return "data"
