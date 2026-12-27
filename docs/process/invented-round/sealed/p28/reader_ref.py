"""Hingewire device (dosing controller), built from sheet.md alone.

Tick conventions of the bench: a level driven at tick t is on the wire at t + 1, and an edge that is on the wire at
tick T is seen by the device at T + 3. All ticks kept in variables below are ticks on the wire.
"""

DRIVE = 1       # from d.drive() to the edge on the wire
LAG = 3         # from the edge on the wire to the moment the device sees it

ORDER, ANSWER, SEAL = 1000, 2000, 3000          # salts
OFFER, WAIT, NEVER = 5, 9, 14                   # verdicts
TAKE, DROP = 12, 6
ANSWER_BYTES = 6                                # 4 data bytes and 2 check bytes


def with_check(data, salt):
    c = (salt + sum((7 + 12 * i) * b for i, b in enumerate(data))) % 4093
    field = 4096 * len(data) + c
    return list(data) + [field >> 8, field & 0xFF]


def send(d, frame, rise):
    """Send a frame whose herald rises at tick ``rise``. Returns the tick of its last edge."""
    yield from d.until(rise - DRIVE)
    rise = d.t + DRIVE
    d.drive("ORD", 1)
    f = rise + d.span(312, 320, 328)
    yield from d.until(f - DRIVE)
    d.drive("ORD", 0)
    pairs = [(b >> s) & 3 for b in frame for s in (6, 4, 2, 0)]
    level, last = 0, f
    for i, p in enumerate(pairs):
        last = f + 64 + 160 * i + 32 * (p + 1) + d.span(-8, 0, 8)
        yield from d.until(last - DRIVE)
        level ^= 1
        d.drive("ORD", level)
    yield from d.until(last)
    return last


def receive(d, order_end):
    """Wait for an answer. Returns None after silence, else (tick of its last edge, bytes or None if incomplete)."""
    # A rise at order_end + 800 still counts; it is seen LAG ticks later.
    seen = yield from d.edge("ANS", "rise", order_end + 800 + LAG + 1 - d.t)
    if seen is None:
        return None
    last = seen - LAG
    seen = yield from d.edge("ANS", "fall", 400)
    if seen is None:
        return last, None
    f = last = seen - LAG
    data = [0] * ANSWER_BYTES
    for i in range(4 * ANSWER_BYTES):
        seen = yield from d.edge("ANS", "any", 400)     # the sheet's longest gap is 272 ticks
        if seen is None:
            return last, None
        last = seen - LAG
        p = (last - f - 64 - 160 * i + 16) // 32 - 1    # the nearest of the four places
        p = min(3, max(0, p))
        data[i // 4] = data[i // 4] << 2 | p
    return last, data


def sound(data, seq):
    return (data is not None and with_check(data[:4], ANSWER) == data
            and data[0] & 15 == seq and data[0] >> 4 in (OFFER, WAIT, NEVER))


def reply(result, tries, ticket=None, stock=None, reason=None):
    return {"result": result, "tries": tries, "ticket": ticket, "stock": stock, "reason": reason}


def setup(d):
    d.drive("ORD", 0)


def transact(d, txn, k):
    action, seq, volume = txn["action"], txn["seq"], txn["volume"]
    # The sheet allows any start up to 120,000 ticks; a short varying delay is enough.
    rise = d.t + d.span(2, 200, 2000)
    for n in range(1, 5):
        order = [action << 4 | txn["channel"], seq << 4 | n, volume >> 8, volume & 0xFF, txn["rate"]]
        end = yield from send(d, with_check(order, ORDER), rise)
        answer = yield from receive(d, end)
        if answer is None:
            if n == 4:
                yield from d.until(end + 1000)
                break
            rise = end + d.span(1500, 1700, 1900)
            continue
        last, data = answer
        if sound(data, seq):
            verdict, stock = data[0] >> 4, data[2] << 8 | data[3]
            if verdict == NEVER:
                return reply("refused", n, stock=stock, reason=data[1])
            if verdict == OFFER:
                take = action in (1, 2) and stock >= volume + txn["reserve"]
                seal = [(TAKE if take else DROP) << 4 | seq, data[1]]
                yield from send(d, with_check(seal, SEAL), last + d.span(120, 300, 480))
                return reply("taken" if take else "dropped", n, ticket=data[1], stock=stock)
        rise = last + d.span(120, 300, 480)
    return reply("lost", 4)
