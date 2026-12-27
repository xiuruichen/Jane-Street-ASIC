"""A correct DRIPLINE device (see sheet.md), with planted faults."""

FAULTS = {
    "wrong_check": "check field of the reply",
    "late_reply": "no reply within 140 ticks",
    "slow_beat": "BEAT stayed high longer than 48",
    "bit_order": "status of the reply",
    "skip_last": "did not take place",
    "answers_all_call": "must not be answered",
    "answers_foreign": "must not be answered",
    "ignores_hinge": "a request with a wrong hinge",
    "ignores_check": "a request with a wrong check field",
    "counts_nibbles": "a request with 1 to 4 surplus cells",
    "unit_first": "transact returned",
    "wrong_return": "transact returned",
    "wrong_priority": "body of the reply",
    "keeps_lane": "let go of LANE later",
    "ready_early": "RDY went high before transact",
    "slow_ready": "RDY went high later than 50000 ticks",
}

LAST = 11                                               # the run has twelve exchanges
BODY = {0x3: ("SENSE", 1), 0x6: ("DOSE", 3), 0xC: ("MARK", 4)}


def setup(d):
    d.drive("BEAT", 0)
    d.drive("RDY", 0)


def step(w, n):
    w = (w + n) & 255
    return (((w << 3) | (w >> 5)) & 255) ^ 0x2D


def split(value, count):
    return [(value >> (4 * i)) & 15 for i in reversed(range(count))]


def join(nibs):
    out = 0
    for n in nibs:
        out = out << 4 | n
    return out


def join_bits(bits):
    return bits[0] * 8 + bits[1] * 4 + bits[2] * 2 + bits[3]


def answer(result, to=None, kind=None, tag=None, value=None):
    return {"result": result, "to": to, "kind": kind, "tag": tag, "value": value}


def lower_ready(d):
    yield from d.sleep(d.span(10, 60, 390))
    d.drive("RDY", 0)


def pulse(d):
    """The high part of a cell. The falling edge is made when it returns."""
    d.drive("BEAT", 1)
    yield from d.sleep(60 if d.fault == "slow_beat" else d.span(36, 42, 48))
    d.drive("BEAT", 0)


def judge_request(d, txn, cells):
    """Returns the nibbles of the reply (None: silence) and the value for the user."""
    damaged = (None, answer("damaged"))
    if d.fault == "counts_nibbles":
        cells = cells[:len(cells) // 5 * 5]
    if d.fault == "unit_first" and len(cells) >= 5 and join_bits(cells[:4]) not in (txn["unit"], 15):
        return None, answer("foreign")
    if len(cells) < 10 or len(cells) % 5:
        return damaged
    nibs = []
    for i in range(0, len(cells), 5):
        a, b, c, e, hinge = cells[i:i + 5]
        if hinge == e and d.fault != "ignores_hinge":
            return damaged
        nibs.append(a * 8 + b * 4 + c * 2 + e)
    if nibs[1] not in BODY:
        return damaged
    kind, size = BODY[nibs[1]]
    if len(nibs) != size + 5:
        return damaged
    w = 0xB4
    for n in nibs[:-2]:
        w = step(w, n)
    if w != join(nibs[-2:]) and d.fault != "ignores_check":
        return damaged
    unit, tag, v = nibs[0], nibs[2], join(nibs[3:-2])
    if unit not in (txn["unit"], 15) and d.fault != "answers_foreign":
        return None, answer("foreign")
    reason, body, value = 0, [], v
    if kind == "SENSE":
        if v > 2:
            reason = 1
        else:
            value = txn[("stock", "heat", "limit")[v]]
            body = split(value, 3)
    elif kind == "DOSE":
        tests = [(v > txn["limit"], 2), (v > txn["stock"], 3)]
        if d.fault == "wrong_priority":
            tests.reverse()
        for broken, number in tests:
            if broken and not reason:
                reason = number
        if not reason:
            body = split(txn["stock"] - v, 3)
    if reason:
        body, value = [reason], reason
    reply = [5 if reason else 0xA, tag] + body
    if d.fault == "wrong_check":
        w ^= 0x01
    for n in reply:
        w = step(w, n)
    reply += split(w, 2)
    back = answer("refused" if reason else "done", "all" if unit == 15 else "me", kind, tag, value)
    if unit == 15 and d.fault != "answers_all_call":
        reply = None
    return reply, back


def transact(d, txn, k):
    if d.fault == "skip_last" and k == LAST:
        return answer("damaged")
    if d.fault != "ready_early" or k == 0:
        yield from d.sleep(d.span(800, 1500, 4000))     # the values are being loaded
    if d.fault == "slow_ready" and k == 1:
        yield from d.sleep(60_000)
    d.drive("RDY", 1)
    yield from d.edge("CALL", "rise")
    d.spawn(lower_ready(d))
    yield from d.sleep(d.span(40, 120, 400) - 4)        # CALL is seen 3 ticks late, and an output shows 1 tick later
    cells = []
    while True:
        yield from pulse(d)
        cells.append(d.level("LANE"))
        if not d.level("CALL"):
            break
        yield from d.sleep(d.span(36, 42, 48))
    reply, back = judge_request(d, txn, cells)
    if reply is None:
        yield from d.sleep(110)
    else:
        yield from d.sleep(200 if d.fault == "late_reply" else d.span(80, 110, 140))
        out = []
        for n in reply:
            bits = [(n >> i) & 1 for i in (3, 2, 1, 0)]
            if d.fault == "bit_order":
                bits.reverse()
            out += bits + [1 - bits[3]]
        for i, bit in enumerate(out):
            if i:
                yield from d.sleep(d.span(36, 42, 48))
            d.drive("LANE", bit)
            yield from pulse(d)
        yield from d.sleep(120 if d.fault == "keeps_lane" else d.span(10, 30, 60))
        d.release("LANE")
        yield from d.sleep(10)
    while d.level("RDY"):                               # a very short exchange may end before RDY has gone low
        yield from d.sleep(10)
    if d.fault == "wrong_return" and back["tag"] is not None:
        back["tag"] ^= 1
    if d.fault == "ready_early":
        d.drive("RDY", 1)
    return back
