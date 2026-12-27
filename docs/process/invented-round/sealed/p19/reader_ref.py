"""STOWAGE head, built from sheet.md alone.

Time bookkeeping: all ticks kept here are ticks on the wire. An input edge is seen LAG ticks after it happened, and
what is driven at tick t is on the wire at t + 1. So "edge at tick X" means: wait until X - 1, then drive.
"""

LAG = 3
LANES = ("L0", "L1", "M")


class NoAnswer(Exception):
    """A REQ edge got no ACK edge. Raised at the very tick at which SEAT has to be lowered."""


class Exchange:
    def __init__(self):
        self.req = 0            # level we drive on REQ
        self.ack = None         # wire tick of the last ACK edge
        self.steps = 0          # acknowledged steps
        self.talking = False    # we drive the lanes


def setup(d):
    d.drive("SEAT", 0)
    d.drive("REQ", 0)
    for n in LANES:
        d.release(n)


# ---- coding ----
def encode(fields):
    """[(g, m), ...] of a message."""
    out, p = [], 0
    for value in fields:
        while True:
            value, x = divmod(value, 4)
            p = (x + p + 1) % 4
            out.append((p, 0 if value else 1))
            if not value:
                break
    return out


# ---- steps ----
def request(d, s, at):
    """REQ edge at wire tick ``at``, then the ACK edge."""
    yield from d.until(at - 1)
    s.req ^= 1
    d.drive("REQ", s.req)
    # We are one tick before the REQ edge; the timeout ends one tick before the fall of SEAT.
    if (yield from d.edge("ACK", "any", d.span(900, 1000, 1100))) is None:      # t9
        raise NoAnswer
    s.ack = d.t - LAG
    s.steps += 1


def send(d, s, fields, lanes_at, req_at):
    """Head talks. The first symbol is on the lanes at ``lanes_at``, the first REQ edge is at ``req_at``."""
    for i, (g, m) in enumerate(encode(fields)):
        if i:
            gap = d.span(30, 60, 600)                       # t3
            lead = min(d.span(16, 24, 60), gap - LAG - 1)   # t2; the old symbol stays until the ACK edge was seen
            req_at = s.ack + gap
            lanes_at = req_at - lead
        yield from d.until(lanes_at - 1)
        d.drive("L0", g & 1)
        d.drive("L1", g >> 1)
        d.drive("M", m)
        s.talking = True
        yield from request(d, s, req_at)
    yield from d.until(s.ack + d.span(0, 30, 60) - 1)       # t4
    let_go(d, s)


def let_go(d, s):
    for n in LANES:
        d.release(n)
    s.talking = False


class Reader:
    """One message of the magazine, read field by field. Made right after the last step of the head's message."""

    def __init__(self, d, s):
        self.d, self.s, self.p = d, s, 0
        self.next = s.ack + d.span(90, 120, 600)            # t5

    def field(self):
        d, s = self.d, self.s
        value, weight = 0, 1
        while True:
            if self.next is None:
                self.next = s.ack + d.span(30, 60, 600)     # t3
            yield from request(d, s, self.next)
            self.next = None
            g, m = d.level("L0") + 2 * d.level("L1"), d.level("M")
            value += weight * ((g - self.p - 1) % 4)
            weight *= 4
            self.p = g
            if m:
                return value


# ---- the exchange ----
def decide(d, s, fields):
    req = d.span(100, 122, 144)                             # t7
    lanes = min(d.span(70, 98, 128), req - 16)              # t6, leaving t2
    yield from send(d, s, fields, s.ack + lanes, s.ack + req)


def talk(d, s, txn, res):
    """Everything between the rise and the fall of SEAT. Fills res."""
    rise = d.t + 1
    d.drive("SEAT", 1)
    first = d.span(40, 100, 400)                            # t1
    lead = min(d.span(16, 24, 60), first)                   # t2
    yield from send(d, s, (txn["bay"], txn["want"]), rise + first - lead, rise + first)

    while True:
        msg = Reader(d, s)
        kind = yield from msg.field()
        if kind == 0:                                       # BARE
            reason = yield from msg.field()
            res.update(end="bare", reason=reason)
            return
        if kind == 3:                                       # SHUT
            res.update(end="shut")
            return
        if kind == 1:                                       # STOCK
            amount = yield from msg.field()
            grade = yield from msg.field()
            break
        if res["again"] >= txn["patience"]:                 # BUSY, patience used up
            yield from decide(d, s, (0,))
            res.update(end="busy")
            return
        before = s.steps
        try:
            yield from decide(d, s, (2,))
        finally:
            res["again"] += s.steps - before                # counts only if acknowledged

    if amount < txn["least"] or grade > txn["worst"]:
        yield from decide(d, s, (0,))
        res.update(end="left", amount=amount, grade=grade)
        return
    taken = min(txn["want"], amount)
    yield from decide(d, s, (1, taken))
    res.update(end="lost", amount=taken, grade=grade)       # stands if the RECEIPT breaks off
    lot = yield from Reader(d, s).field()
    res.update(end="taken", lot=lot)


def transact(d, txn, k):
    s = Exchange()
    res = {"end": "silent", "amount": None, "grade": None, "lot": None, "reason": None, "again": 0, "steps": 0}

    rise = d.t + d.span(10, 40, 400)                        # our own small delay after the call
    if "fall" in d.mem:
        rise = max(rise, d.mem["fall"] + d.span(400, 500, 1000))    # t12
    yield from d.until(rise - 1)

    try:
        yield from talk(d, s, txn, res)
        yield from d.until(s.ack + d.span(90, 145, 200) - 1)        # t8
    except NoAnswer:
        pass                                                # already at the right tick (t9)

    # Close
    fall = d.t + 1
    d.drive("SEAT", 0)
    d.mem["fall"] = fall
    todo = []
    if s.talking:
        todo.append((d.span(0, 30, 60), "lanes"))           # t11
    if s.req:
        todo.append((d.span(20, 60, 100), "req"))           # t10
    for delay, what in sorted(todo):
        yield from d.until(fall + delay - 1)
        if what == "lanes":
            let_go(d, s)
        else:
            d.drive("REQ", 0)
    yield from d.until(fall)
    yield from d.wait("ACK", 0, 300)                        # the magazine's part of the close, at most 200 ticks

    res["steps"] = s.steps
    return res
