"""A correct Emberline device (kiln controller), with planted faults."""

FAULTS = {
    "check_not_complemented": "check field of the request",
    "verdict_not_chained": "check field of the verdict",
    "late_verdict": "the verdict begins",
    "long_clock_high": "clock CK high",
    "digit_order": "request byte",
    "skip_last": "never started",
    "answers_refusal": "extra clock edge",
    "accepts_damaged": "verdict byte",
    "trips_at_ceiling": "verdict byte",
    "lanes_not_returned": "T lanes",
    "gives_up_early": "clock",
    "gives_up_late": "closing pulse",
    "no_closing_pulse": "closing pulse",
    "ignores_b1_of_readings": "verdict byte",
    "ignores_b1_of_refusal": "verdict",
    "wrong_return": "returned",
}

WEIGHTS = (3, 5, 11, 13)
LAST = 9            # the test has ten exchanges


def setup(d):
    for name in ("CK", "T1", "T0"):
        d.drive(name, 0)


def check_number(data, start):
    return 1023 - (start + sum(WEIGHTS[i % 4] * b for i, b in enumerate(data))) % 1024


def pause(d, ticks):
    if ticks > 0:
        yield from d.sleep(ticks)


def send(d, data, start, request=False):
    """Sends a request or a verdict. Returns the tick at which CK was last driven low."""
    c = check_number(data, start)
    if request and d.fault == "check_not_complemented":
        c = 1023 - c
    shifts = (0, 2, 4, 6) if d.fault == "digit_order" else (6, 4, 2, 0)
    digits = [(b >> s) & 3 for b in data for s in shifts] + [(c >> s) & 3 for s in (8, 6, 4, 2, 0)]
    d.drive("CK", 1)
    yield from d.sleep(d.span(84, 96, 108))
    d.drive("CK", 0)
    state = 0
    for q in digits:
        low = d.span(22, 30, 38)
        change = min(d.span(0, 6, 12), low - 10)
        yield from pause(d, change)
        state = (state + q + 1) % 4
        d.drive("T1", state >> 1)
        d.drive("T0", state & 1)
        yield from pause(d, low - change)
        d.drive("CK", 1)
        yield from d.sleep(60 if d.fault == "long_clock_high" else d.span(22, 30, 38))
        d.drive("CK", 0)
    fall = d.t
    if not (request and d.fault == "lanes_not_returned"):
        yield from pause(d, d.span(0, 15, 40))
        d.drive("T1", 0)
        d.drive("T0", 0)
    return fall


def read(d, limit):
    """Clocks a reply. Returns its digits, whether HAVE ended it, and the tick at which CK was last driven low."""
    digits, state = [], 0
    while True:
        d.drive("CK", 1)
        yield from d.sleep(d.span(22, 30, 38))
        d.drive("CK", 0)
        new = 2 * d.level("S1") + d.level("S0")
        digits.append((new - state - 1) % 4)
        state = new
        ended = not d.level("HAVE")
        if ended or len(digits) == limit:
            return digits, ended, d.t
        yield from d.sleep(d.span(22, 30, 38))


def judge_reply(digits, ended, count, start, fault):
    """Returns the bytes of a good reply, or None if it is damaged."""
    if not ended or len(digits) < 9 or (len(digits) - 5) % 4:
        return None
    values = []
    for i in range(0, len(digits) - 5, 4):
        a, b, c, e = digits[i:i + 4]
        values.append(64 * a + 16 * b + 4 * c + e)
    check = 0
    for q in digits[-5:]:
        check = 4 * check + q
    if check != check_number(values, start):
        return None
    if len(values) == count + 1 and (values[0] == 0xA0 + count or fault == "ignores_b1_of_readings"):
        return values
    if len(values) == 1 and (values[0] >> 4 == 5 or fault == "ignores_b1_of_refusal"):
        return values
    return None


def transact(d, txn, k):
    result = {"status": "silent", "readings": [], "reason": None, "repeats": 0}
    if d.fault == "skip_last" and k == LAST:
        return result
    count, ceiling = txn["count"], txn["ceiling"]
    request = [0x60 + txn["zone"], 16 * count + txn["ticket"], txn["soak"]]
    start = check_number(request, 77)
    chain = 77 if d.fault == "verdict_not_chained" else start
    fall = yield from send(d, request, 77, request=True)

    for attempt in range(2):
        patience = {"gives_up_early": 1500, "gives_up_late": 3800}.get(d.fault) or d.span(2500, 3000, 3500)
        if (yield from d.wait("HAVE", 1, fall + patience - d.t)) is None:
            if d.fault != "no_closing_pulse":
                d.drive("CK", 1)
                yield from d.sleep(d.span(84, 96, 108))
                d.drive("CK", 0)
            break
        yield from d.sleep(d.span(30, 80, 200) - 4)     # HAVE was seen 3 ticks late, CK shows 1 tick later
        digits, ended, fall = yield from read(d, 4 * (count + 1) + 5)
        values = judge_reply(digits, ended, count, start, d.fault)
        wait = 220 if d.fault == "late_verdict" else d.span(40, 90, 140)
        if values is None:
            yield from d.sleep(wait)
            if d.fault == "accepts_damaged":
                yield from send(d, [0xC1, 0], chain)
                result["status"] = "take"
                break
            fall = yield from send(d, [0xC8 if attempt else 0xC4, len(digits)], chain)
            if attempt:
                result["status"] = "damaged"
            else:
                result["repeats"] = 1
            continue
        if len(values) == 1:                            # a refusal; readings have at least two bytes
            result["status"], result["reason"] = "refused", values[0] & 15
            if d.fault == "answers_refusal":
                yield from d.sleep(wait)
                yield from send(d, [0xC1, 0], chain)
            break
        readings = values[1:]
        limit = ceiling - 1 if d.fault == "trips_at_ceiling" else ceiling
        above = [i for i, r in enumerate(readings) if r > limit]
        yield from d.sleep(wait)
        yield from send(d, [0xC2, above[0]] if above else [0xC1, max(readings)], chain)
        result["status"], result["readings"] = "trip" if above else "take", readings
        break

    if d.fault == "wrong_return":
        result["repeats"] += 1
    return result
