"""CISTERN device (reagent cartridge), built from sheet.md alone.

Clock conventions of the bench: an edge on the wire at tick E is seen by the device at E + SEE, and a level that the
device sets at tick T is on the wire at T + ACT. All variables below hold WIRE ticks unless the name says otherwise.
"""

SEE = 3         # wire edge -> the device sees it
ACT = 1         # the device drives -> the wire changes

LOOK, DRAW, FILL, NOTE = 1, 6, 9, 12
DONE, PART, DENY, HUH = 3, 5, 10, 12
SIZES = {LOOK: (0,), DRAW: (4,), FILL: (2,), NOTE: tuple(range(0, 9))}


# ---- numbers ----
def check_of(seed, nibbles):
    s = seed + sum((5 * i - 2) * n for i, n in enumerate(nibbles, 1))
    return 240 - s % 241


def split(value, count):
    """Lowest nibble first."""
    return [(value >> (4 * i)) & 15 for i in range(count)]


def join(nibbles):
    return sum(n << (4 * i) for i, n in enumerate(nibbles))


# ---- wire ----
def line_edge(d, which, end):
    """Next edge of LINE as a wire tick, or None if there is none up to wire tick ``end`` (None: wait for ever)."""
    left = None if end is None else end + SEE - d.t
    if left is not None and left <= 0:
        return None
    t = yield from d.edge("LINE", which, left)
    return None if t is None else t - SEE


def put(d, tick, level):
    """Make LINE have this level from wire tick ``tick`` on."""
    yield from d.until(tick - ACT)
    if level:
        d.release("LINE")
    else:
        d.drive("LINE", 0)


def receive(d, hinge):
    """Receive the groups and the tail. ``hinge``: end of the mark.

    Returns (nibbles, tick of the last edge), or (nibbles, None) if the message was cut; in that case it returns
    only when the exchange is over.
    """
    nibbles, rise, total = [], hinge, 6
    while len(nibbles) < total:
        value = 0
        for n in range(1, 5):
            middle = hinge + 60 * n + 30
            while True:
                e = yield from line_edge(d, "any", middle)
                if e is None:
                    break
                if d.level("LINE"):
                    rise = e
            value = value << 1 | d.level("LINE")
        e = yield from line_edge(d, "any", hinge + 330)         # 294 to 306 are allowed
        if e is None:                                           # no hinge edge: cut
            yield from d.until(rise + 360 + SEE)
            return nibbles, None
        hinge = e
        if d.level("LINE"):
            rise = e
        nibbles.append(value)
        if len(nibbles) == 4:
            total = 4 + 2 * nibbles[3] + 2
    last = yield from line_edge(d, "rise", None)
    return nibbles, last


def send(d, start, nibbles):
    """Send a message whose mark begins at wire tick ``start``. Returns the tick of its last edge."""
    yield from put(d, start, 0)
    hinge = start + d.span(378, 390, 402)
    yield from put(d, hinge, 1)
    level = 1
    for nibble in nibbles:
        for n in range(1, 5):
            bit = nibble >> (4 - n) & 1
            if bit != level:
                yield from put(d, hinge + d.span(60 * n - 6, 60 * n, 60 * n + 6), bit)
                level = bit
        hinge += d.span(294, 300, 306)
        level = 1 - level
        yield from put(d, hinge, level)
    if level:
        yield from put(d, hinge + d.span(54, 60, 66), 0)
    last = hinge + d.span(114, 120, 126)
    yield from put(d, last, 1)
    return last


# ---- ledger ----
def decide(txn, kind, body):
    """Returns verdict, moved, new, reply body as nibbles."""
    stock = txn["stock"]
    size = len(body) // 2
    if kind not in SIZES or size not in SIZES[kind]:
        return HUH, 0, stock, []
    if kind == LOOK:
        return DONE, 0, stock, split(stock, 4) + split(txn["lot"], 4)
    if kind == NOTE:
        return DONE, 0, stock, []
    if kind == DRAW:
        want, floor = join(body[:4]), join(body[4:8])
        free = stock - txn["reserve"]
        if want <= free:
            verdict, moved = DONE, want
        elif floor <= free:
            verdict, moved = PART, free
        else:
            verdict, moved = DENY, 0
        new = stock - moved
    else:
        amount = join(body)
        room = txn["cap"] - stock
        verdict, moved = (DONE, amount) if amount <= room else (PART, room)
        new = stock + moved
    return verdict, moved, new, split(moved, 4) + split(new, 4)


# ---- interface of the bench ----
def setup(d):
    d.drive("RDY", 0)
    d.release("LINE")


def transact(d, txn, k):
    d.drive("RDY", 1)
    first = yield from line_edge(d, "fall", None)
    yield from d.until(first + d.span(0, 100, 300) - ACT)       # below 4 ticks the bench's delay decides
    d.drive("RDY", 0)
    hinge = yield from line_edge(d, "rise", None)

    nibbles, last = yield from receive(d, hinge)
    if last is None:
        return {"event": "cut", "groups": len(nibbles)}
    check = join(nibbles[-2:])
    if check != check_of(90, nibbles[:-2]):
        return {"event": "damaged"}
    to, kind, turn = nibbles[:3]
    body = nibbles[4:-2]
    data = [join(body[i:i + 2]) for i in range(0, len(body), 2)]
    if to == 15:
        return {"event": "heard", "turn": turn, "data": data}
    if to != txn["id"]:
        return {"event": "other", "to": to}

    verdict, moved, new, answer = decide(txn, kind, body)
    reply = [txn["id"], verdict, turn, len(answer) // 2] + answer
    reply += split(check_of(check, reply), 2)
    end = yield from send(d, last + d.span(72, 108, 144), reply)

    yield from d.until(end + SEE + 5)                           # let the echo of the own last edge pass
    nod = yield from line_edge(d, "fall", end + 240)
    if nod is not None:
        yield from line_edge(d, "rise", None)
    sealed = int(nod is not None)
    return {"event": "served", "kind": kind, "turn": turn, "verdict": verdict,
            "moved": moved if sealed else 0, "stock": new if sealed else txn["stock"],
            "sealed": sealed, "data": data if kind == NOTE else []}
