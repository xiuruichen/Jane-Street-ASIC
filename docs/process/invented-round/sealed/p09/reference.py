"""Cellarwalk: a correct cartridge, with planted faults."""

FAULTS = {
    "late_reply": "did not start within 480 ticks",
    "slow_ack": "did not follow message stride",
    "early_slip": "SLIP rose too early",
    "digit_order": "wrong reply digit",
    "lanes_swapped": "wrong reply digit",
    "left_minus_floor": "wrong reply digit",
    "zero_from_empty_refused": "wrong reply digit",
    "empty_before_sealed": "wrong reply digit",
    "zero_before_sealed": "wrong reply digit",
    "no_lane_setup":"was not stable",
    "skip_last": "never took place",
    "answer_stamp": "must not be answered",
    "follow_reserved": "must be balked at",
    "toe_stuck_after_slip": "TOE was not 0",
    "rdy_late": "RDY did not fall",
    "wrong_return": "transact returned",
}

RING = ((0, 0), (1, 0), (1, 1), (0, 1))
LAG = 3             # the device sees an edge this many ticks after it happened
LAST = 11           # number of the last exchange, for the fault that leaves it out


def setup(d):
    for n in ("TOE", "YA", "YB", "SLIP", "RDY"):
        d.drive(n, 0)


def put(d, tick, name, level):
    """Make an edge that is on the wire at ``tick``."""
    yield from d.until(tick - 1)
    d.drive(name, level)


def patience(d):
    return 700 if d.fault == "early_slip" else d.span(1088, 1200, 1312)


def slip(d):
    """Abandon the exchange and wait for the peer to come to rest."""
    d.drive("SLIP", 1)
    if d.fault != "toe_stuck_after_slip":
        d.drive("TOE", 0)
    d.drive("YA", 0)
    d.drive("YB", 0)
    rest = d.t + 1
    while d.level("HEEL") or d.level("XA") or d.level("XB"):
        yield from d.change(("HEEL", "XA", "XB"))
        rest = d.t - LAG
    yield from put(d, rest + d.span(108, 200, 292), "SLIP", 0)


def number(d, v):
    digits = [v >> s & 3 for s in (0, 2, 4, 6)]
    return digits[::-1] if d.fault == "digit_order" else digits


def value(digits):
    return sum(x << 2 * i for i, x in enumerate(digits))


def send(d, digits, heel, toe):
    """Send a reply. heel, toe: the last edges of the message. Returns the number of strides that were followed."""
    pos = level = 0
    for j, digit in enumerate(digits):
        if j == 0:
            t = max(toe + 48, heel + d.span(100, 260, 470))
            if d.fault == "late_reply":
                t = heel + 560
        else:
            t = heel + d.span(48, 100, 290)
        pos = (pos + digit + 1) % 4
        level ^= 1
        a, b = RING[pos]
        if d.fault == "lanes_swapped":
            a, b = b, a
        yield from d.until(t - 1 if d.fault == "no_lane_setup" else t - 26)
        d.drive("YA", a)
        d.drive("YB", b)
        yield from put(d, t, "TOE", level)
        if (yield from d.wait("HEEL", level, patience(d))) is None:
            yield from slip(d)
            return j
        heel = d.t - LAG
    yield from d.until(heel + d.span(8, 60, 230) - 1)
    d.drive("YA", 0)
    d.drive("YB", 0)
    yield from d.sleep(2)
    return len(digits)


def transact(d, txn, k):
    if d.fault == "skip_last" and k == LAST:
        return {"end": "balked"}
    yield from d.sleep(d.span(10, 200, 2000))
    d.drive("RDY", 1)

    pos = level = 0
    heard, total = [], 2
    while len(heard) < total:
        level ^= 1
        if not heard:
            yield from d.wait("HEEL", 1)
        elif (yield from d.wait("HEEL", level, patience(d))) is None:
            yield from slip(d)
            return {"end": "lapsed", "heard": len(heard)}
        heel = d.t - LAG
        new = RING.index((d.level("XA"), d.level("XB")))
        digit = (new - pos - 1) % 4
        pos = new
        toe = heel + d.span(10, 60, 232)
        if not heard:
            if d.fault == "rdy_late":
                d.spawn(put(d, heel + 400, "RDY", 0))
            else:
                yield from put(d, min(toe, heel + d.span(8, 40, 232)), "RDY", 0)
            if digit == 3 and d.fault != "follow_reserved":
                yield from d.until(toe - 1)
                yield from slip(d)
                return {"end": "balked"}
        if d.fault == "slow_ack":
            toe = heel + 300
        yield from put(d, toe, "TOE", level)
        heard.append(digit)
        if len(heard) == 2:
            total = {0: 2, 1: 6, 2: 6 + 4 * digit}.get(heard[0], 2)

    kind, well = heard[0], heard[1]
    if kind == 2:
        if d.fault == "answer_stamp":
            yield from send(d, [0, txn["warmth"]], heel, toe)
        yield from d.sleep(2)
        return {"end": "stored", "kind": 2, "stamp": [value(heard[i:i + 4]) for i in range(2, total, 4)]}

    have = txn["stock"][well]
    free = max(0, have - txn["floor"])
    sealed = txn["sealed"] >> well & 1
    amount, granted = value(heard[2:]), 0
    if d.fault == "empty_before_sealed" and not free:
        verdict = 2
    elif d.fault == "zero_before_sealed" and kind == 1 and amount == 0:
        verdict = 0
    elif sealed:
        verdict = 3
    elif d.fault == "zero_from_empty_refused" and kind == 1 and not free:
        verdict = 2
    elif kind == 0:
        verdict = 0 if free else 2
    elif amount <= free:
        verdict, granted = 0, amount
    elif free:
        verdict, granted = 1, free
    else:
        verdict = 2
    reply = [verdict, txn["warmth"]]
    if kind == 0:
        reply += number(d, have)
    else:
        left = have - granted
        if d.fault == "left_minus_floor":
            left = max(0, left - txn["floor"])
        reply += number(d, granted) + number(d, left)

    followed = yield from send(d, reply, heel, toe)
    if followed < len(reply):
        return {"end": "unheard", "kind": kind, "followed": followed}
    if kind == 0:
        return {"end": "answered", "kind": 0, "well": well, "verdict": verdict}
    if d.fault == "wrong_return":
        amount = granted + 1
    return {"end": "answered", "kind": 1, "well": well, "amount": amount, "verdict": verdict, "granted": granted}
