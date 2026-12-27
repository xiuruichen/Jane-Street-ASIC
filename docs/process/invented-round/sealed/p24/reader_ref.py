"""Emberline kiln controller (the device), built from sheet.md alone.

Tick bookkeeping: a level driven at tick t is on the wire at t + 1, and a wire change is seen LAG ticks late.
Intervals between two of the device's own edges need no correction; intervals that start at a HAVE edge do.
"""

LAG = 3             # the device sees each wire this many ticks late
OUT = 1             # a drive is on the wire this many ticks later

TAKE, TRIP, AGAIN, VOID = 0xC1, 0xC2, 0xC4, 0xC8
WEIGHTS = (3, 5, 11, 13)
REQUEST_START = 77


def check_number(start, data):
    return 1023 - (start + sum(WEIGHTS[i % 4] * b for i, b in enumerate(data))) % 1024


def to_digits(data, check):
    digits = [b >> shift & 3 for b in data for shift in (6, 4, 2, 0)]
    return digits + [check >> shift & 3 for shift in (8, 6, 4, 2, 0)]


def number(digits):
    value = 0
    for q in digits:
        value = 4 * value + q
    return value


def lanes(d, state):
    d.drive("T1", state >> 1)
    d.drive("T0", state & 1)


def send(d, start, data, check):
    """Send a request or verdict whose opening pulse is driven at tick ``start``. Returns the tick of the last fall."""
    yield from d.until(start)
    rise = d.t
    d.drive("CK", 1)
    yield from d.until(rise + d.span(84, 96, 108))
    d.drive("CK", 0)
    fall = d.t
    state = 0
    for q in to_digits(data, check):
        low = d.span(22, 30, 38)
        yield from d.until(fall + d.span(0, 6, low - 10))
        state = (state + q + 1) % 4
        lanes(d, state)
        yield from d.until(fall + low)
        rise = d.t
        d.drive("CK", 1)
        yield from d.until(rise + d.span(22, 30, 38))
        d.drive("CK", 0)
        fall = d.t
    yield from d.until(fall + d.span(0, 15, 40))
    lanes(d, 0)
    d.mem["last_fall"] = fall
    return fall


def receive(d, fall, limit):
    """Wait for HAVE and clock one reply. Returns (digits, HAVE after the last digit, tick of the last fall).
    If HAVE does not rise in time after the CK fall driven at tick ``fall``, sends the closing pulse, returns None."""
    give_up = fall + d.span(2500, 3000, 3500)
    seen = yield from d.wait("HAVE", 1, give_up - d.t)
    if seen is None:
        rise = d.t
        d.drive("CK", 1)
        yield from d.until(rise + d.span(84, 96, 108))
        d.drive("CK", 0)
        d.mem["last_fall"] = d.t
        return None
    yield from d.until(seen - LAG - OUT + d.span(30, 80, 200))
    digits, state = [], 0
    while True:
        rise = d.t
        d.drive("CK", 1)
        yield from d.until(rise + d.span(22, 30, 38))
        # The peer changed its wires at most 13 ticks after the rise, so they are settled here even LAG ticks late.
        new = 2 * d.level("S1") + d.level("S0")
        have = d.level("HAVE")
        d.drive("CK", 0)
        fall = d.t
        digits.append((new - state - 1) % 4)
        state = new
        if not have or len(digits) == limit:
            d.mem["last_fall"] = fall
            return digits, have, fall
        yield from d.until(fall + d.span(22, 30, 38))


def judge_reply(digits, have, count, start):
    """Returns ("readings", list), ("refusal", reason) or None for a damaged reply."""
    n = len(digits)
    if have or n not in (9, 4 * (count + 1) + 5):
        return None
    data = [number(digits[i:i + 4]) for i in range(0, n - 5, 4)]
    if number(digits[-5:]) != check_number(start, data):
        return None
    if n == 9:
        return ("refusal", data[0] & 15) if data[0] >> 4 == 5 else None
    return ("readings", data[1:]) if data[0] == 0xA0 + count else None


def setup(d):
    d.drive("CK", 0)
    lanes(d, 0)


def transact(d, txn, k):
    count, ceiling = txn["count"], txn["ceiling"]
    limit = 4 * (count + 1) + 5
    request = [0x60 + txn["zone"], 16 * count + txn["ticket"], txn["soak"]]
    c = check_number(REQUEST_START, request)
    repeats = 0

    def result(status, readings=(), reason=None):
        return {"status": status, "readings": list(readings), "reason": reason, "repeats": repeats}

    start = d.t
    if "last_fall" in d.mem:
        start = max(start, d.mem["last_fall"] + d.span(100, 200, 400))
    fall = yield from send(d, start, request, c)

    while True:
        got = yield from receive(d, fall, limit)
        if got is None:
            return result("silent")
        digits, have, fall = got
        good = judge_reply(digits, have, count, c)
        if good and good[0] == "refusal":
            return result("refused", reason=good[1])
        if good:
            status, readings = "take", good[1]
            verdict = [TAKE, max(readings)]
            above = [i for i, r in enumerate(readings) if r > ceiling]
            if above:
                status, verdict = "trip", [TRIP, above[0]]
        else:
            status, readings = "damaged", []
            verdict = [VOID if repeats else AGAIN, len(digits)]
        fall = yield from send(d, fall + d.span(40, 90, 140), verdict, check_number(c, verdict))
        if verdict[0] != AGAIN:
            return result(status, readings)
        repeats = 1
