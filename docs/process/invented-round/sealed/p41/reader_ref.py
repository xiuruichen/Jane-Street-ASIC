"""HAGGLE device (controller side), built from sheet.md alone. Interface: see softbench.py.

Every time below is meant as seen on the wires. The bench shows a wire to the device LAG ticks late, and a level that the
device sets at tick t is on the wire at t + 1. Both are corrected for, so that the full ranges of the sheet are used.
"""
LAG = 3             # an edge that the device sees at tick t was on the wire at t - LAG
FREE = LAG + 1      # earliest tick after an edge at which the device can answer it on a wire

LANES = ("LA", "LB", "LC")
HEAD, TAIL = "HEAD", "TAIL"
LOW = {0: ("LA",), 1: ("LB",), 2: ("LC",), 3: ("LA", "LB"), HEAD: ("LB", "LC"), TAIL: ("LA", "LC"), None: ()}
SYMBOL = {frozenset(low): s for s, low in LOW.items() if low}

KEEP = object()     # leave the lanes as they are

T1 = (60, 100, 400)
T2 = (40, 90, 400)
T3 = (40, 90, 150)
T4 = (40, 90, 400)
T5 = T6 = 30
T7 = 20
T8 = (0, 10, 40)
T9 = 300

# Pump messages: kind -> fields after the kind, (name, bits)
FIRST_REPLY = {1: (("offer", 12), ("grade", 4)), 2: (("wait", 8),)}
SLIP = {3: (("lot", 16), ("left", 12))}


def dibits(value, bits):
    return [value >> i & 3 for i in range(0, bits, 2)]


def parity(body):
    p = [0, 0, 0, 1]
    for j in range(2 * len(body)):
        bit = body[j // 2] >> (j % 2) & 1
        p[j % 3] ^= bit
        if j // 3 % 2:
            p[3] ^= bit
    return [p[0] + 2 * p[1], p[2] + 2 * p[3]]


def message(*fields):
    """Symbols of a message from (value, bits) pairs, the kind first."""
    body = [s for value, bits in fields for s in dibits(value, bits)]
    return [HEAD] + body + parity(body) + [TAIL]


class Link:
    """One exchange. ``last`` is the wire tick of the edge from which the next time counts."""

    def __init__(self, d):
        self.d, self.last, self.phase = d, 0, 0

    def at(self, tick):
        """Wait so that what is driven next appears on the wire at ``tick``."""
        yield from self.d.until(tick - 1)

    def lead(self, least, gap):
        """How long before the STEP edge something changes: from the sheet's minimum up to right after the last edge."""
        most = gap - FREE
        return self.d.span(least, min(least + 10, most), most)

    def put(self, symbol):
        for n in LANES:
            if n in LOW[symbol]:
                self.d.drive(n, 0)
            else:
                self.d.release(n)

    def open(self):
        d = self.d
        if "fell" in d.mem:
            yield from self.at(d.mem["fell"] + T9)
        d.drive("OPEN", 1)
        self.last = d.t + 1

    def step(self, gap, lanes=KEEP, deal=False):
        """One step: lanes or DEAL first, then the STEP edge ``gap`` ticks after the last edge, then the GOT edge."""
        d, edge = self.d, self.last + gap
        if lanes is not KEEP:
            yield from self.at(edge - self.lead(T5, gap))       # T6 is the same 30 ticks
            self.put(lanes)
        if deal:
            yield from self.at(edge - self.lead(T7, gap))
            d.drive("DEAL", 1)
        yield from self.at(edge)
        self.phase ^= 1
        d.drive("STEP", self.phase)
        self.last = (yield from d.wait("GOT", self.phase)) - LAG

    def send(self, symbols, first=T2):
        for i, s in enumerate(symbols):
            yield from self.step(self.d.span(*(T2 if i else first)), lanes=s)

    def read(self, lanes=KEEP):
        yield from self.step(self.d.span(*T2), lanes=lanes)
        return SYMBOL.get(frozenset(n for n in LANES if self.d.level(n) == 0))

    def receive(self, kinds):
        """Reads a pump message. Returns its kind and its fields."""
        yield from self.read(lanes=None)                        # HEAD; our own lanes are let go before it
        kind = yield from self.read()
        out = {}
        for name, bits in kinds[kind]:
            out[name] = 0
            for shift in range(0, bits, 2):
                out[name] |= (yield from self.read()) << shift
        for _ in range(3):                                      # two parity dibits (need no check) and TAIL
            yield from self.read()
        return kind, out

    def close(self, limits, holding=False):
        d = self.d
        gap = d.span(*limits)
        fall = self.last + gap
        todo = [(fall, 0, lambda: d.drive("OPEN", 0)),
                (fall + d.span(*T8), 1, lambda: d.drive("STEP", 0)),
                (fall + d.span(*T8), 2, lambda: d.drive("DEAL", 0))]
        if holding:             # TAIL of PASS: may go at any time from its GOT edge to the end of T8
            todo.append((self.last + d.span(FREE, gap + T8[1], gap + T8[2]), 3, lambda: self.put(None)))
        for tick, _, act in sorted(todo, key=lambda x: x[:2]):
            yield from self.at(tick)
            act()
        d.mem["fell"] = fall
        yield from d.sleep(1)   # the last change is on the wire when transact returns


def setup(d):
    for n in ("OPEN", "STEP", "DEAL"):
        d.drive(n, 0)
    for n in LANES:
        d.release(n)


def transact(d, txn, k):
    link = Link(d)
    yield from link.open()
    yield from link.send(message((1, 2), (txn["bay"], 6), (txn["want"], 12)), first=T1)

    kind, got = yield from link.receive(FIRST_REPLY)
    if kind == 2:
        yield from link.close(T3)
        return {"result": "shut", "wait": got["wait"]}

    offer, grade = got["offer"], got["grade"]
    reason = (1 if offer < txn["least"] else 0) + (2 if grade < txn["grade"] else 0)
    yield from link.step(d.span(*T3), deal=not reason)          # handover

    if reason:
        yield from link.send(message((3, 2), (reason, 2)))
        yield from link.close(T4, holding=True)
        return {"result": "passed", "reason": reason, "offer": offer, "grade": grade}

    amount = min(txn["want"], offer)
    yield from link.send(message((2, 2), (amount, 12)))
    _, slip = yield from link.receive(SLIP)
    yield from link.close(T3)
    return {"result": "taken", "amount": amount, "offer": offer, "grade": grade,
            "lot": slip["lot"], "left": slip["left"]}
