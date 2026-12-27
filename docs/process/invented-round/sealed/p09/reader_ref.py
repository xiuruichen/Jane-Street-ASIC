"""Cellarwalk device (reagent cartridge), built from sheet.md alone.

All tick variables named *_at are ticks ON THE WIRE. The device sees an input edge LAG ticks after it happened, and a
level that it drives at tick t is on the wire at t + 1. An edge wanted on the wire at x is thus driven at x - 1.
"""

LAG = 3
RING = ((0, 0), (1, 0), (1, 1), (0, 1))     # position -> lane A, lane B
PEER_WIRES = ("HEEL", "XA", "XB")


class Lapse(Exception):
    """No HEEL edge came in time. It is raised at the tick at which SLIP has to be driven."""


def setup(d):
    for name in ("TOE", "YA", "YB", "SLIP", "RDY"):
        d.drive(name, 0)


# ---- helpers ----
def soon(d, tick):
    """The wanted wire tick, or the earliest one that is still possible."""
    return max(tick, d.t + 1)


def play(d, events):
    """Put (wire tick, wire, level) events on the wires. Returns when the last of them is visible."""
    for tick, name, level in sorted(events):
        yield from d.until(tick - 1)
        d.drive(name, level)
    if events:
        yield from d.until(max(e[0] for e in events))


def drop_ready(d, tick):
    yield from d.until(tick - 1)
    d.drive("RDY", 0)


def next_heel(d, level, toe_at):
    """Wait for the HEEL edge after our TOE edge at toe_at. Returns its wire tick, or raises Lapse (D8)."""
    slip_at = toe_at + d.span(1080, 1200, 1320)
    seen = yield from d.wait("HEEL", level, slip_at - 1 - d.t)
    if seen is None:
        raise Lapse
    return seen - LAG


def number(digits):
    return digits[0] + 4 * digits[1] + 16 * digits[2] + 64 * digits[3]


def digits_of(value):
    return [value >> s & 3 for s in (0, 2, 4, 6)]


def message_length(digits):
    """Strides of the message as far as they are known from the digits received so far."""
    if digits[0] == 0:
        return 2
    if digits[0] == 1:
        return 6
    return 2 if len(digits) < 2 else 2 + 4 * (digits[1] + 1)


def message_over(digits):
    if digits[0] == 2 and len(digits) < 2:
        return False
    return len(digits) == message_length(digits)


def decide(txn, digits):
    """Returns the reply digits and the user's result."""
    kind, well = digits[0], digits[1]
    stock = txn["stock"][well]
    free = max(0, stock - txn["floor"])
    sealed = txn["sealed"] >> well & 1
    if kind == 0:
        verdict = 3 if sealed else 0 if free > 0 else 2
        return ([verdict, txn["warmth"]] + digits_of(stock),
                {"end": "answered", "kind": 0, "well": well, "verdict": verdict})
    amount = number(digits[2:6])
    if sealed:
        verdict, granted = 3, 0
    elif amount <= free:
        verdict, granted = 0, amount
    elif free > 0:
        verdict, granted = 1, free
    else:
        verdict, granted = 2, 0
    return ([verdict, txn["warmth"]] + digits_of(granted) + digits_of(stock - granted),
            {"end": "answered", "kind": 1, "well": well, "amount": amount, "verdict": verdict, "granted": granted})


def abandon(d):
    """SLIP is to be driven now. Brings the link back to rest (D9, D10)."""
    d.drive("SLIP", 1)
    slip_at = d.t + 1
    yield from play(d, [(slip_at + d.span(0, 0, 40), n, 0) for n in ("TOE", "YA", "YB")])
    base = slip_at
    while any(d.level(n) for n in PEER_WIRES):
        yield from d.change(PEER_WIRES)
        base = max(slip_at, d.t - LAG)
    yield from play(d, [(soon(d, base + d.span(100, 200, 300)), "SLIP", 0)])


def lane_events(d, position, toe_at):
    """Changes of YA and YB for a stride whose TOE edge comes at toe_at (D6). Each lane has a time of its own."""
    room = toe_at - (d.t + 1)
    return [(toe_at - d.span(20, 25, room), name, level) for name, level in zip(("YA", "YB"), RING[position])]


# ---- one exchange ----
def transact(d, txn, k):
    d.drive("RDY", 1)
    seen = yield from d.wait("HEEL", 1)             # no time limit before the first HEEL edge
    heel_at = seen - LAG
    ready_low_at = heel_at + d.span(0, 40, 240)
    d.spawn(drop_ready(d, ready_low_at))            # may overlap the first strides

    result = yield from exchange(d, txn, heel_at)

    yield from d.until(max(d.t, ready_low_at) + 4)  # a short STAMP can be over before RDY has fallen
    return result


def exchange(d, txn, heel_at):
    # Message: HEEL leads, TOE follows
    digits, old = [], 0
    while True:
        new = RING.index((d.level("XA"), d.level("XB")))
        digits.append((new - old - 1) % 4)
        old = new
        level = len(digits) % 2                     # odd strides rise, even strides fall
        toe_at = soon(d, heel_at + d.span(0, 60, 240))          # D1
        if digits[0] == 3:
            yield from d.until(toe_at - 1)
            yield from abandon(d)
            return {"end": "balked"}
        if message_over(digits):
            break
        yield from d.until(toe_at - 1)
        d.drive("TOE", level)
        try:
            heel_at = yield from next_heel(d, 1 - level, toe_at)
        except Lapse:
            yield from abandon(d)
            return {"end": "lapsed", "heard": len(digits)}

    last = [(toe_at, "TOE", 0)]                     # the TOE edge that completes the message
    if digits[0] == 2:
        yield from play(d, last)
        body = digits[2:]
        return {"end": "stored", "kind": 2, "stamp": [number(body[i:i + 4]) for i in range(0, len(body), 4)]}

    # Reply: TOE leads, HEEL follows. The first TOE edge keeps D3 (max) and D4 (min) together.
    reply, result = decide(txn, digits)
    lo, hi = toe_at + 40, heel_at + 480
    toe_at = d.span(lo, min(hi, max(lo, heel_at + 260)), hi)
    position = 0
    for i, digit in enumerate(reply):
        if i:
            toe_at = heel_at + d.span(40, 100, 300)             # D5
        position = (position + digit + 1) % 4
        level = 1 - i % 2
        yield from play(d, last + lane_events(d, position, toe_at))
        last = []
        yield from d.until(toe_at - 1)
        d.drive("TOE", level)
        try:
            heel_at = yield from next_heel(d, level, toe_at)
        except Lapse:
            yield from abandon(d)
            return {"end": "unheard", "kind": digits[0], "followed": i}

    # D7: only lanes that are not at rest yet have to move
    yield from play(d, [(soon(d, heel_at + d.span(0, 60, 240)), n, 0)
                        for n, v in zip(("YA", "YB"), RING[position]) if v])
    return result
