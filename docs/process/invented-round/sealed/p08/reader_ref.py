"""PARLEY supply station (the device), built from sheet.md alone.

Tick bookkeeping: all absolute times below are ticks on the wire.
  - the device sees an edge 3 ticks after it happened (SEEN_LATE)
  - a level driven at tick t is on the wire at t + 1 (see at())
"""

SEEN_LATE = 3
S, M, L = 0, 1, 2
TIMES = {S: (48, 60, 72), M: (88, 100, 112), L: (128, 140, 152)}
BITS = {1: 30, 2: 18}               # intervals of WANT and CONTENT, by kind
OUTCOME = ("full", "trimmed", "deferred")


def to_bits(value, n):
    return [(value >> i) & 1 for i in range(n)]


def to_int(bits):
    return sum(b << i for i, b in enumerate(bits))


def check(bits, start):
    r = start
    for b in bits:
        x = (r & 1) ^ b
        r >>= 1
        if x:
            r ^= 0xCD
    return r


def at(d, tick):
    """Wait so that what is driven next appears on the wire at ``tick``."""
    yield from d.until(tick - 1)


def send(d, first, fields, start):
    """Send a message whose first edge is at ``first``. Returns (last edge, check), after the release."""
    bits = [b for value, n in fields for b in to_bits(value, n)]
    chk = check(bits, start)
    bits += to_bits(chk, 8)

    lead = d.span(0, 20, 40)        # optional low drive before the first edge
    if lead:
        yield from at(d, first - lead)
        d.drive("LINE", 0)
    yield from at(d, first)
    d.drive("LINE", 1)
    tick = first + d.span(220, 240, 260)
    yield from at(d, tick)
    level = 0
    d.drive("LINE", level)

    prev = L
    for b in bits:
        prev = (prev + 1 + b) % 3
        tick += d.span(*TIMES[prev])
        yield from at(d, tick)
        level ^= 1
        d.drive("LINE", level)

    yield from at(d, tick + d.span(20, 40, 60))
    d.release("LINE")
    return tick, chk


def receive(d):
    """Receive WANT or CONTENT. Returns (all bits, tick of the last edge)."""
    yield from d.edge("LINE", "rise")
    before = yield from d.edge("LINE", "fall")
    bits, prev, n = [], L, 2
    while len(bits) < n:
        now = yield from d.edge("LINE")
        width = now - before
        before = now
        size = S if width < 80 else M if width < 120 else L
        step = (size - prev) % 3
        if step == 0:
            raise ValueError("interval %d has the length of its neighbour (%d ticks)" % (len(bits) + 1, width))
        bits.append(step - 1)
        prev = size
        if len(bits) == 2:
            n = BITS[to_int(bits)]
    return bits, before - SEEN_LATE


def setup(d):
    d.drive("GATE", 0)
    d.mem["turn"] = 13
    d.mem["end"] = None


def transact(d, txn, k):
    ceiling = txn["ceiling"]

    # The sheet gives no upper limit for the start that would be useful as a span, only 120,000 ticks.
    first = d.t + d.span(50, 300, 2000)
    if d.mem["end"] is not None:
        first = max(first, d.mem["end"] + 300)
    _, ask_check = yield from send(
        d, first, [(0, 2), (txn["slot"], 4), (ceiling, 8), (d.mem["turn"], 4)], 0x5C)

    bits, last = yield from receive(d)
    if to_int(bits[:2]) == 2:
        heat = to_int(bits[2:10])
        d.mem["end"] = last
        return {"outcome": "content", "heat": heat - 256 if heat > 127 else heat}

    most, least, soft = to_int(bits[2:10]), to_int(bits[10:18]), to_int(bits[18:22])
    want_check = check(bits[:22], ask_check)
    if most <= ceiling:
        result, amount = 0, most
    elif least <= ceiling:
        result, amount = 1, ceiling
    else:
        result, amount = 2, least - ceiling

    end, _ = yield from send(
        d, last + d.span(150, 300, 480), [(3, 2), (result, 2), (amount, 8)], want_check)
    d.mem["turn"] = (d.mem["turn"] + 1) % 16

    if result != 2:
        rise = end + d.span(200, 300, 400)
        yield from at(d, rise)
        d.drive("GATE", 1)
        g = 240 + 40 * soft
        end = rise + d.span(g - 20, g, g + 20)
        yield from at(d, end)
        d.drive("GATE", 0)
    d.mem["end"] = end
    yield from d.until(end + SEEN_LATE)     # return only when the exchange is over on the wire
    return {"outcome": OUTCOME[result], "most": most, "least": least, "soft": soft, "amount": amount}
