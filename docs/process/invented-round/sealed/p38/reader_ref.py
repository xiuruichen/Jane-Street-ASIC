"""QUARTERDECK device (supply shelf), built from sheet.md alone.

All instants are computed as ticks on the wires. The device sees an edge LAG ticks after it happened, and what it
drives at tick t is on the wire at tick t + 1; seen() and at() hide both offsets.
"""

LAG = 3                                             # softbench: the device sees each wire 3 ticks late
RING = ((0, 0), (1, 0), (1, 1), (0, 1))             # position -> (A, B), section 3

ASK, PROBE, NOTE, YIELD = range(4)


def setup(d):
    for name in ("RDY", "BEAT", "DA", "DB"):
        d.drive(name, 0)


# ---- time ----
def seen(d, name, level):
    """Wait for a level; returns the tick at which the edge was on the wire."""
    yield from d.wait(name, level)
    return d.t - LAG


def at(d, tick, name, level):
    """Make a wire change at this tick (or as soon as possible, if that is over)."""
    yield from d.until(tick - 1)
    d.drive(name, level)


# ---- numbers ----
def quarters(value, n=6):
    return [value >> 2 * i & 3 for i in range(n)]


def number(qs):
    return sum(q << 2 * i for i, q in enumerate(qs))


# ---- request ----
def request_length(head):
    kind, _, mode = head
    return {ASK: 9, PROBE: 3, NOTE: 3 + 8 * (mode + 1), YIELD: 9}[kind]


def receive(d, hail):
    """Clock the request in. ``hail``: tick of the rise of HAIL."""
    got, position, total = [], 0, 3
    rise = hail + d.span(120, 240, 600)                                 # T3
    while True:
        yield from at(d, rise, "BEAT", 1)
        fall = rise + d.span(48, 60, 72)                                # T4
        yield from d.until(fall - 1)
        # The new position is there at most 30 ticks after the rise (T6); we look at the wires of 44 ticks or more after.
        new = RING.index((d.level("PA"), d.level("PB")))
        d.drive("BEAT", 0)
        got.append((new - position) % 4)
        position = new
        if len(got) == 3:
            total = request_length(got)
        if len(got) == total:
            return got
        rise = fall + d.span(48, 60, 120)                               # T5


# ---- reply ----
def move(d, times, position):
    """Bring DA and DB to a position, each wire at its own tick."""
    for tick, name, level in sorted(zip(times, ("DA", "DB"), RING[position])):
        yield from at(d, tick, name, level)


def send(d, hail_fell, message):
    position = 0
    t8 = d.span(60, 200, 480)                                           # T8
    rise = hail_fell + t8
    times = [rise - d.span(12, 30, t8 - LAG - 1) for _ in "AB"]         # T9, and never before HAIL has fallen
    for i, q in enumerate(message):
        position = (position + q) % 4
        yield from move(d, times, position)
        yield from at(d, rise, "BEAT", 1)
        fall = rise + d.span(48, 60, 72)                                # T4
        yield from at(d, fall, "BEAT", 0)
        if i < len(message) - 1:
            low = d.span(48, 60, 120)                                   # T5
            times = [fall + d.span(12, 30, low - 12) for _ in "AB"]     # T10, leaves at least 12 ticks for T9
            rise = fall + low
    yield from move(d, [fall + d.span(12, 30, 200) for _ in "AB"], 0)   # T11
    yield from d.sleep(2)                                               # the zeros are on the wires now


# ---- decisions, section 5 ----
def decide_ask(h, floor, mode, amount):
    v = max(0, h - floor)
    if amount <= v:
        lead, grant = 2, amount
    elif mode in (1, 3) and v > 0:
        lead, grant = 1, v
    elif mode == 2 and 0 < amount // 2 <= v:
        lead, grant = 1, amount // 2
    else:
        lead, grant = 0, 0
    return lead, grant, h if mode == 3 else h - grant


def decide_yield(h, cap, amount):
    return (2, h + amount) if h + amount <= cap else (1, cap)


# ---- one exchange ----
def transact(d, txn, k):
    headroom, floor, cap = list(txn["headroom"]), txn["floor"], txn["cap"]
    d.drive("RDY", 1)
    hail = yield from seen(d, "HAIL", 1)
    # T2 can be longer than T3, so RDY falls beside the clock.
    d.spawn(at(d, hail + d.span(0, 100, 300), "RDY", 0))

    got = yield from receive(d, hail)
    kind, rail, mode = got[:3]
    body = got[3:]
    hail_fell = yield from seen(d, "HAIL", 0)

    if kind == NOTE:
        return {"kind": "NOTE", "rail": rail, "data": [number(body[i:i + 4]) for i in range(0, len(body), 4)]}

    if kind == PROBE:
        message = [3]
        for i in range(mode + 1):
            message += quarters(headroom[(rail + i) % 4])
        result = {"kind": "PROBE", "rail": rail, "count": mode + 1}
    elif kind == ASK:
        amount = number(body)
        lead, grant, left = decide_ask(headroom[rail], floor, mode, amount)
        message = [lead] + quarters(grant) + quarters(left)
        result = {"kind": "ASK", "rail": rail, "mode": mode, "amount": amount,
                  "lead": lead, "grant": grant, "left": left}
    else:
        amount = number(body)
        lead, left = decide_yield(headroom[rail], cap, amount)
        message = [lead] + quarters(left)
        result = {"kind": "YIELD", "rail": rail, "mode": mode, "amount": amount, "lead": lead, "left": left}

    yield from send(d, hail_fell, message)
    return result
