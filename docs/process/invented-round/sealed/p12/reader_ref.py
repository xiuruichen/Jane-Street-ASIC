"""TAPSTER tap head (the device), built from sheet.md alone. Interface: see softbench.py."""

SEEN = 3            # the device sees every edge this many ticks late
LONG = 88           # CK high longer than this is a closing pulse (cell: 44..56, closing: 120..160)

LOOK, POUR, TALLY, CHALK = 1, 2, 4, 7
SIZE = {LOOK: 3, POUR: 5, TALLY: 3, CHALK: 4}           # bytes with head and check
LEVEL, POURED, SUM, REFUSED, GARBLED = 0x9, 0xA, 0xB, 0xE, 0xF
START_REQUEST, START_GARBLED = 0x5A, 0xA6


def check_byte(data, r):
    for byte in data:
        for i in range(8):
            f = (r ^ (byte >> i)) & 1
            r >>= 1
            if f:
                r ^= 0xC6
    return r


def cells_of(data):
    """All cells of a message, guards included, in order of sending."""
    cells = []
    for i, byte in enumerate(data):
        bits = [(byte >> n) & 1 for n in range(8)]
        cells += bits + [(sum(bits) + i) & 1]
    return cells


def decide(cells, txn):
    """Section 5. Returns (reply bytes or None, event, ticket, fields)."""

    def garbled(reason):
        body = [GARBLED << 4, reason]
        return body + [check_byte(body, START_GARBLED)], "garbled", None, [reason]

    if len(cells) % 9:
        return garbled(1)
    groups = [cells[n:n + 9] for n in range(0, len(cells), 9)]
    if any((sum(g) + i) & 1 for i, g in enumerate(groups)):
        return garbled(2)
    data = [sum(bit << n for n, bit in enumerate(g[:8])) for g in groups]
    if not data or check_byte(data[:-1], START_REQUEST) != data[-1]:
        return garbled(3)

    kind, ticket, check = data[0] >> 4, data[0] & 15, data[-1]
    stock = txn["stock"]

    def answer(code, body, event, fields):
        body = [code << 4 | ticket] + body
        return body + [check_byte(body, check)], event, ticket, fields

    def refused(reason):
        return answer(REFUSED, [reason], "refused", [kind, reason])

    if kind not in SIZE:
        return refused(1)
    if len(data) != SIZE[kind]:
        return refused(2)

    if kind == LOOK:
        tap = data[1]
        if tap > 3:
            return refused(3)
        return answer(LEVEL, [stock[tap] >> 8, stock[tap] & 255, txn["warmth"]], "look", [tap])

    if kind == POUR:
        tap, amount = data[1], data[2] << 8 | data[3]
        if tap > 3 or amount == 0:
            return refused(3)
        if txn["barred"] >> tap & 1:
            return refused(4)
        if amount > stock[tap]:
            return refused(5)
        left = stock[tap] - amount
        return answer(POURED, [left >> 8, left & 255], "pour", [tap, amount])

    if kind == TALLY:
        mask = data[1]
        if not 1 <= mask <= 15:
            return refused(3)
        total = sum(stock[n] for n in range(4) if mask >> n & 1)
        return answer(SUM, [total >> 16, total >> 8 & 255, total & 255], "tally", [mask])

    return None, "chalk", ticket, [data[1] << 8 | data[2]]


def before(d, tick):
    """Wait so that a change made now is on the wire at ``tick`` (a change shows one tick after it is made)."""
    yield from d.until(tick - 1)


def ck(d, which):
    """Wait for an edge of CK. Returns the tick at which it really was on the wire."""
    seen = yield from d.edge("CK", which)
    return seen - SEEN


def lower_ready(d, first_rise):
    yield from before(d, first_rise + d.span(0, 100, 400))
    d.drive("RDY", 0)


def setup(d):
    d.drive("RDY", 0)


def transact(d, txn, k):
    # The sheet gives only a deadline of 100,000 ticks and no nominal; see reader_notes.md for this choice.
    yield from before(d, d.t + d.span(0, 600, 3000))
    d.drive("RDY", 1)

    # Request: a pulse is known as cell or closing pulse only when it falls. LINE is still held then.
    cells, first = [], True
    while True:
        rise = yield from ck(d, "rise")
        if first:
            d.spawn(lower_ready(d, rise))
            first = False
        fall = yield from ck(d, "fall")
        if fall - rise > LONG:
            break
        cells.append(d.level("LINE"))

    reply, event, ticket, fields = decide(cells, txn)
    receipt = None
    if reply is not None:
        yield from before(d, fall + d.span(40, 200, 480))
        d.drive("LINE", 1)                              # the lift
        for bit in cells_of(reply):
            rise = yield from ck(d, "rise")
            yield from before(d, rise + d.span(0, 10, 30))
            d.drive("LINE", bit)
        rise = yield from ck(d, "rise")                 # closing pulse
        yield from before(d, rise + d.span(0, 10, 30))
        d.release("LINE")
        yield from ck(d, "fall")
        receipt = d.level("LINE")
    return {"event": event, "ticket": ticket, "fields": fields, "receipt": receipt}
