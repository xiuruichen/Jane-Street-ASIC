"""Larder Link, device side (see sheet.md).

Tick bookkeeping: a level driven at tick T is on the wire at T + 1, and an edge of the peer is seen 3 ticks after it
happened. All times below are corrected so that the sheet's ranges hold on the wire itself.
"""

LEVELS = ((40, 48, 56), (72, 80, 88), (104, 112, 120))      # short, mid, long
TAIL = (152, 160, 168)
START = (100, 200, 300)
REACTION = (20, 80, 140)
FINISH = (100, 200, 300)

FENCE = 8
ASK, GIVE, SEAL, PULL, KEEP, HELD = 1, 2, 3, 4, 5, 6

SEEN_LATE = 3       # wire -> device
DRIVE_LATE = 1      # device -> wire


def octal(value, count):
    """Most significant digit first."""
    return [(value >> (3 * i)) & 7 for i in range(count - 1, -1, -1)]


def number(digits):
    out = 0
    for x in digits:
        out = out * 8 + x
    return out


def check_digits(digits):
    """Check of a frame sent by the device."""
    a, b, c = 5, 2, 7
    for x in digits:
        a_new = (b + 3 * x + 1) % 8
        b_new = c ^ a_new
        c_new = (a + b_new) % 8
        a, b, c = a_new, b_new, c_new
    return [a, b, c]


def send(d, tick, digits):
    """Sends a frame whose first edge is on the wire at ``tick``. Returns the wire tick of its last edge."""
    for value in [FENCE] + digits + check_digits(digits):
        for level, weight in ((1, value // 3), (0, value % 3)):
            yield from d.until(tick - DRIVE_LATE)
            d.drive("UP", level)
            tick += d.span(*LEVELS[weight])
    yield from d.until(tick - DRIVE_LATE)
    d.drive("UP", 1)
    tick += d.span(*TAIL)
    yield from d.until(tick - DRIVE_LATE)
    d.drive("UP", 0)
    return tick


def weight_of(length):
    return 0 if length < 64 else 1 if length < 96 else 2


def receive(d):
    """Returns (kind, field digits, wire tick of the last edge)."""
    values = []
    rise = yield from d.edge("DOWN", "rise")
    while True:
        fall = yield from d.edge("DOWN", "fall")
        if fall - rise >= 136:                              # the tail
            break
        high = weight_of(fall - rise)
        rise = yield from d.edge("DOWN", "rise")
        values.append(3 * high + weight_of(rise - fall))
    digits = values[1:-3]                                   # without fence and check
    return digits[0], digits[1:], fall - SEEN_LATE


def lower_bay(d, tick):
    """BAY falls on the wire at ``tick``; comes back when it has fallen."""
    yield from d.until(tick - DRIVE_LATE)
    d.drive("BAY", 0)
    yield from d.sleep(2)


def setup(d):
    d.drive("BAY", 0)
    d.drive("UP", 0)


def transact(d, txn, k):
    edition, portions = txn["edition"], txn["portions"]
    pulls = []

    d.drive("BAY", 1)
    tick = d.t + DRIVE_LATE + d.span(*START)
    yield from send(d, tick, [ASK] + octal(txn["slot"], 2) + octal(edition, 3) + [len(portions) - 1])

    while True:
        kind, fields, last = yield from receive(d)
        tick = last + d.span(*REACTION)
        if kind == PULL:
            offset, count = fields
            pulls.append(8 * offset + count)
            digits = [GIVE, offset, count]
            for portion in portions[offset:offset + count]:
                digits += octal(portion, 3)
            yield from send(d, tick, digits)
        elif kind == KEEP:
            receipt = number(fields)
            last = yield from send(d, tick, [SEAL] + octal(receipt ^ edition, 3))
            yield from lower_bay(d, last + d.span(*FINISH))
            return {"outcome": "kept", "value": receipt, "pulls": pulls}
        elif kind == HELD:
            yield from lower_bay(d, tick)
            return {"outcome": "held", "value": number(fields), "pulls": pulls}
        else:
            raise ValueError("unknown kind %d from the peer" % kind)
