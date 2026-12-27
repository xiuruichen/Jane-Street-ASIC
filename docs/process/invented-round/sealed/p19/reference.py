"""A correct STOWAGE head, with planted faults."""

LANES = ("L0", "L1", "M")
LAG = 3                 # an edge seen now happened this many ticks ago
LAST = 11               # number of the last exchange of a run (used by one fault only)

FAULTS = {
    "late_decision": "deadline",
    "digit_order": "the rules give",
    "plain_digits": "the rules give",
    "marker_missing": "the rules give",
    "last_left_out": "never took place",
    "answers_bare": "must not be answered",
    "gives_up_early": "allowed are 900 to 1100",
    "takes_too_much": "DECISION step",
    "one_again_too_many": "DECISION step",
    "least_is_exclusive": "DECISION step",
    "lets_go_late": "had not let go",
    "short_setup": "steady for 16 ticks",
    "returns_offer": "transact returned amount",
    "steps_off_by_one": "transact returned steps",
    "lost_before_take_acked": "transact returned end",
    "busy_before_leave_acked": "transact returned end",
    "left_before_leave_acked": "transact returned end",
    "counts_unacked_again":"transact returned again",
    "forgets_again_when_silent": "transact returned again",
    "asks_before_looking": "DECISION step",
}


class Silent(Exception):
    pass


def setup(d):
    d.drive("SEAT", 0)
    d.drive("REQ", 0)


def digits(n):
    out = [n & 3]
    n >>= 2
    while n:
        out.append(n & 3)
        n >>= 2
    return out


def encode(d, fields):
    out, g = [], 0
    for f in fields:
        ds = digits(f)
        if d.fault == "digit_order":
            ds.reverse()
        for j, x in enumerate(ds):
            g = x if d.fault == "plain_digits" else (x + g + 1) % 4
            last = j == len(ds) - 1 and d.fault != "marker_missing"
            out.append((g, int(last)))
    return out


def at(d, tick):
    """Sleep so that a drive done now shows on the wire at this tick."""
    yield from d.until(tick - 1)


def step(d, s, tick):
    """One REQ edge at the given tick, and the wait for its ACK edge."""
    yield from at(d, tick)
    s["req"] ^= 1
    d.drive("REQ", s["req"])
    tr = d.t + 1
    limit = d.span(900, 1000, 1100)
    if d.fault == "gives_up_early":
        limit = 600
    if (yield from d.edge("ACK", "any", tr + limit - 1 - d.t)) is None:
        s["end"] = tr + limit
        raise Silent
    s["ref"] = d.t - LAG
    s["steps"] += 1


def send(d, s, fields, first):
    """first: (min, nominal, max) from s["ref"] to the first REQ edge."""
    window = first
    for g, m in encode(d, fields):
        tick = s["ref"] + d.span(*window)
        before = 6 if d.fault == "short_setup" else d.span(16, 24, 30)
        yield from at(d, tick - before)
        d.drive("L0", g & 1)
        d.drive("L1", g >> 1)
        d.drive("M", m)
        yield from step(d, s, tick)
        window = (30, 60, 600)
    yield from at(d, s["ref"] + (80 if d.fault == "lets_go_late" else d.span(6, 30, 60)))
    for n in LANES:
        d.release(n)


def field(d, s):
    """Reads one field of the magazine's message."""
    value = shift = 0
    while True:
        yield from step(d, s, s["ref"] + (d.span(90, 120, 600) if s["first"] else d.span(30, 60, 600)))
        s["first"] = False
        g, m = d.level("L0") + 2 * d.level("L1"), d.level("M")
        value |= ((g - s["g"] - 1) % 4) << shift
        shift += 2
        s["g"] = g
        if m:
            return value


def turn(s):
    s["first"], s["g"] = True, 0


def talk(d, s, txn, out):
    decide = (100, 122, 144)
    if d.fault == "late_decision":
        decide = (170, 180, 190)
    yield from send(d, s, [txn["bay"], txn["want"]], (40, 100, 400))
    while True:
        turn(s)
        kind = yield from field(d, s)
        if kind == 0:
            reason = yield from field(d, s)
            if d.fault == "answers_bare":
                yield from send(d, s, [0], decide)
            out.update(end="bare", reason=reason)
            return
        if kind == 3:
            out["end"] = "shut"
            return
        if kind == 2:
            allowed = txn["patience"] + (d.fault == "one_again_too_many")
            if d.fault == "asks_before_looking":
                allowed = max(1, allowed)
            if out["again"] < allowed:
                if d.fault == "counts_unacked_again":
                    out["again"] += 1
                    yield from send(d, s, [2], decide)
                else:
                    yield from send(d, s, [2], decide)
                    out["again"] += 1
                continue
            if d.fault == "busy_before_leave_acked":
                out["end"] = "busy"
            yield from send(d, s, [0], decide)
            out["end"] = "busy"
            return
        amount = yield from field(d, s)
        grade = yield from field(d, s)
        least = txn["least"] + (d.fault == "least_is_exclusive")
        if amount < least or grade > txn["worst"]:
            if d.fault == "left_before_leave_acked":
                out.update(end="left", amount=amount, grade=grade)
            yield from send(d, s, [0], decide)
            out.update(end="left", amount=amount, grade=grade)
            return
        taken = txn["want"] if d.fault == "takes_too_much" else min(txn["want"], amount)
        if d.fault == "lost_before_take_acked":
            out.update(end="lost", amount=taken, grade=grade)
        yield from send(d, s, [1, taken], decide)
        out.update(end="lost", amount=amount if d.fault == "returns_offer" else taken, grade=grade)
        turn(s)
        out["lot"] = yield from field(d, s)
        out["end"] = "taken"
        return


def transact(d, txn, k):
    out = {"end": "silent", "amount": None, "grade": None, "lot": None, "reason": None, "again": 0, "steps": 0}
    if d.fault == "last_left_out" and k == LAST:
        return out
    if "fall" in d.mem:
        yield from at(d, d.mem["fall"] + d.span(400, 500, 1000))
    d.drive("SEAT", 1)
    s = {"req": 0, "ref": d.t + 1, "steps": 0, "end": None}
    try:
        yield from talk(d, s, txn, out)
        end = s["ref"] + d.span(90, 145, 200)
    except Silent:
        end = s["end"]
        if d.fault == "forgets_again_when_silent":
            out["again"] = 0
    yield from at(d, end)
    d.drive("SEAT", 0)
    fall = d.mem["fall"] = d.t + 1
    lanes, req = fall + d.span(4, 30, 60), fall + d.span(20, 60, 100)
    for tick, what in sorted([(lanes, "lanes"), (req, "req")]):
        yield from at(d, tick)
        if what == "req":
            d.drive("REQ", 0)
        else:
            for n in LANES:
                d.release(n)
    yield from d.sleep(10)
    out["steps"] = s["steps"] - (d.fault == "steps_off_by_one")
    return out
