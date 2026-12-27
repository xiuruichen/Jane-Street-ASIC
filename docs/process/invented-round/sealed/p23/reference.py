"""A correct Larder Link device, with planted faults."""

FAULTS = {
    "wrong_check": "check digits",
    "late_reply": "within 140 ticks after the last edge of PULL",
    "bad_length": "is not a legal length",
    "digit_order": "GIVE has portion",
    "skip_last": "not carried out",
    "answers_held": "HELD must not be answered",
    "wrong_return": "transact returned",
    "plain_seal": "SEAL has seal",
    "early_finish": "earlier than 100 ticks",
    "ignores_offset": "GIVE has portion",
    "early_return": "transact returned before BAY fell",
}

EXCHANGES = 8
LENGTHS = ((40, 48, 56), (72, 80, 88), (104, 112, 120))


def octal(value, n):
    return [(value >> (3 * i)) & 7 for i in range(n - 1, -1, -1)]


def number(digits):
    value = 0
    for x in digits:
        value = 8 * value + x
    return value


def check_digits(digits):
    a, b, c = 5, 2, 7
    for x in digits:
        old = a
        a = (b + 3 * x + 1) % 8
        b = c ^ a
        c = (old + b) % 8
    return [a, b, c]


def setup(d):
    d.drive("BAY", 0)
    d.drive("UP", 0)


def say(d, body):
    """Send one frame on UP, beginning now."""
    check = check_digits(body)
    if d.fault == "wrong_check":
        check[2] ^= 1
    for value in [8] + body + check:
        d.drive("UP", 1)
        yield from d.sleep(d.span(*LENGTHS[value // 3]))
        d.drive("UP", 0)
        if d.fault == "bad_length" and value % 3 == 1:
            yield from d.sleep(96)
        else:
            yield from d.sleep(d.span(*LENGTHS[value % 3]))
    d.drive("UP", 1)
    yield from d.sleep(d.span(152, 160, 168))
    d.drive("UP", 0)


def weigh(length):
    return 0 if length < 64 else 1 if length < 96 else 2


def listen(d):
    """Receive one frame on DOWN. Returns its digits without fence and check, right after the last edge."""
    values = []
    rise = yield from d.edge("DOWN", "rise")
    while True:
        fall = yield from d.edge("DOWN", "fall")
        if fall - rise > 136:
            return values[1:-3]
        high = weigh(fall - rise)
        rise = yield from d.edge("DOWN", "rise")
        values.append(3 * high + weigh(rise - fall))


def react(d):
    """Reaction time. The edge was seen 3 ticks late, and a new level shows 1 tick after it is driven."""
    if d.fault == "late_reply":
        yield from d.sleep(200)
    else:
        yield from d.sleep(d.span(16, 76, 136))


def lower_bay_later(d, ticks):
    """Only for the early_return fault: BAY falls in time, but transact has returned already."""
    yield from d.sleep(ticks)
    d.drive("BAY", 0)


def transact(d, txn, k):
    if d.fault == "skip_last" and k == EXCHANGES - 1:
        return {"outcome": "held", "value": 0, "pulls": []}
    portions, edition, pulls = txn["portions"], txn["edition"], []
    d.drive("BAY", 1)
    yield from d.sleep(d.span(100, 200, 300))
    yield from say(d, [1] + octal(txn["slot"], 2) + octal(edition, 3) + [len(portions) - 1])
    while True:
        answer = yield from listen(d)
        kind = answer[0]
        if kind == 4:
            offset, count = answer[1:3]
            pulls.append(8 * offset + count)
            body = [2, offset, count]
            first = 0 if d.fault == "ignores_offset" else offset
            for value in portions[first:first + count]:
                digits = octal(value, 3)
                body += digits[::-1] if d.fault == "digit_order" else digits
            yield from react(d)
            yield from say(d, body)
            continue
        value = number(answer[1:4])
        if kind == 5:
            yield from react(d)
            yield from say(d, [3] + octal(value if d.fault == "plain_seal" else value ^ edition, 3))
            if d.fault == "early_return":
                d.spawn(lower_bay_later(d, 200))
                return {"outcome": "kept", "value": value, "pulls": pulls}
            yield from d.sleep(10 if d.fault == "early_finish" else d.span(100, 200, 300))
            outcome = "kept"
        else:
            if d.fault == "early_return":
                d.spawn(lower_bay_later(d, 76))
                return {"outcome": "held", "value": value, "pulls": pulls}
            # the late_reply fault concerns GIVE and SEAL only
            yield from d.sleep(d.span(16, 76, 136))
            if d.fault == "answers_held":
                yield from say(d, [3] + octal(value ^ edition, 3))
                yield from d.sleep(d.span(100, 200, 300))
            outcome = "held"
        d.drive("BAY", 0)
        yield from d.sleep(10)
        if d.fault == "wrong_return":
            value ^= 1
        return {"outcome": outcome, "value": value, "pulls": pulls}
