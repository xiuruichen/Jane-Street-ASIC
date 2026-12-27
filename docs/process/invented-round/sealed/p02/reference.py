"""A correct TALLYRUN device, with planted faults."""

FAULTS = {
    "wrong_check": "check byte",
    "late_reply": "no reply began",
    "early_reply": "too early",
    "slow_runs": "fits no digit",
    "digit_order": "the reply carries",
    "byte_order": "the reply carries",
    "skip_last": "never took place",
    "answers_shout": "must not be answered",
    "silent_on_damage": "no reply began",
    "ready_stays_high": "RDY did not go low",
    "wrong_return": "transact returned",
    "early_return": "before the reply was over",
}

LAST = 11           # number of the last exchange, for the fault "skip_last"
SEEN = 3            # an edge is seen this many ticks after it happened
ACT = 1             # a change is on the wire this many ticks after it was ordered


def setup(d):
    d.drive("RDY", 0)
    d.release("LINE")


def tally(seed, body):
    t = seed
    for b in body:
        t = (3 * t + b) % 256
    return 255 - t


def receive(d):
    """Returns (bytes, fault code or 0, time at which the last rising edge was seen)."""
    d.drive("RDY", 1)
    yield from d.edge("LINE", "fall")
    yield from d.sleep(d.span(10, 60, 290) - SEEN - ACT)
    if d.fault != "ready_stays_high":
        d.drive("RDY", 0)
    last = yield from d.wait("LINE", 1)
    digits, bad = [], 0
    while True:
        low = yield from d.edge("LINE", "fall", 300)
        if low is None:
            return [], bad or 3, last
        rise = yield from d.edge("LINE", "rise")
        for length in (low - last, rise - low):
            if length >= 230:
                bad = 2
            digits.append(min(3, max(0, (length - 40) // 40)))
        last = rise
        if not bad and len(digits) >= 4:
            data = [sum(v << (2 * j) for j, v in enumerate(digits[i:i + 4])) for i in range(0, len(digits), 4)]
            if len(digits) == 4 * (((data[0] >> 3) & 7) + 2):
                return data, 0, last


def decide(d, msg, bad, txn):
    """Returns (kind, tag, payload) of the reply or None, and the result for the user."""
    if not bad and tally(90, msg[:-1]) != msg[-1]:
        bad = 1
    if bad:
        return (7, 0, [bad]), {"result": "fault", "tag": None, "value": bad}
    kind, tag, p = msg[0] & 7, msg[0] >> 6, msg[1:-1]
    n, stock = len(p), txn["stock"]

    def number(v):
        return [v >> 8, v & 255] if d.fault == "byte_order" else [v & 255, v >> 8]

    def result(name, value):
        return {"result": name, "tag": tag, "value": value}

    reason = 0
    if kind in (0, 6, 7):
        reason = 1
    elif (kind == 1 and n != 0) or (kind in (2, 3) and n != 2) or (kind == 4 and n == 0) or (kind == 5 and n != 1):
        reason = 2
    elif kind == 2:
        amount = p[0] | p[1] << 8
        reason = 3 if amount == 0 else 4 if amount > stock else 0
    elif kind == 3 and (p[1] == 0 or p[1] > 7 or p[0] + p[1] > 8):
        reason = 3
    if reason:
        return (6, tag, [reason]), result("fault" if d.fault == "wrong_return" else "refused", reason)
    if kind == 1:
        return (1, tag, number(stock) + [txn["grade"]]), result("status", None)
    if kind == 2:
        return (2, tag, number(stock - amount)), result("grant", amount)
    if kind == 3:
        return (3, tag, txn["page"][p[0]:p[0] + p[1]]), result("data", [p[0], p[1]])
    if kind == 4:
        return (4, tag, [sum(p) & 255]), result("label", p)
    return ((4, tag, p) if d.fault == "answers_shout" else None), result("shout", p[0])


def send(d, kind, tag, payload):
    body = [kind | len(payload) << 3 | tag << 6] + payload
    check = tally(165, body)
    if d.fault == "wrong_check":
        check = (check + 1) & 255
    shifts = (6, 4, 2, 0) if d.fault == "digit_order" else (0, 2, 4, 6)
    d.drive("LINE", 0)
    yield from d.sleep(d.span(248, 260, 272))
    d.release("LINE")
    for i, v in enumerate((b >> s) & 3 for b in body + [check] for s in shifts):
        length = 60 + 40 * v
        yield from d.sleep(length + 16 if d.fault == "slow_runs" else d.span(length - 8, length, length + 8))
        if i % 2:
            d.release("LINE")
        else:
            d.drive("LINE", 0)
    yield from d.sleep(10)


def transact(d, txn, k):
    if d.fault == "skip_last" and k == LAST:
        yield from d.sleep(1000)
        return {"result": "status", "tag": 0, "value": None}
    yield from d.sleep(d.span(20, 200, 800))            # loading the values
    msg, bad, last = yield from receive(d)
    reply, result = decide(d, msg, bad, txn)
    if d.fault == "silent_on_damage" and result["result"] == "fault":
        reply = None
    if reply is None:
        yield from d.sleep(10)
        return result
    lo, nominal, hi = (380, 420, 460) if bad else (70, 105, 140)
    delay = d.span(lo, nominal, hi)
    if d.fault == "late_reply":
        delay = hi + 50
    if d.fault == "early_reply":
        delay = lo - 30
    start = last - SEEN + delay - ACT
    if d.fault == "early_return":
        d.spawn(send_at(d, start, reply))
    else:
        yield from send_at(d, start, reply)
    return result


def send_at(d, start, reply):
    yield from d.until(start)
    yield from send(d, *reply)
