"""Reference dosing head for DOSELANE."""

FAULTS = {
    "bad_check": "check field",             # last bit of the reply's check is wrong
    "unchained": "check field",             # the reply's check does not start from the message's check
    "late": "within 480 ticks",             # claims the lanes after the deadline
    "slow_lane": "within 40 ticks",         # reply symbols come too late after the CK rise
    "holds_lanes": "let go of the lanes",   # keeps the lanes too long after the reply
    "symbol_order": "wrong reply bytes",    # low pair of bits first
    "byte_order": "wrong reply bytes",      # high byte first
    "left_out": "not carried out",          # the last exchange is left out
    "answers_foreign": "must not be answered",
    "answers_notice": "must not be answered",
    "answers_garbled": "must not be answered",
    "early_cut": "ERR rose",                # gives a message up too soon
    "never_cut": "ERR must give",           # does not notice that a message was broken off
    "ready_long": "RDY went low",           # shows ready too long
    "wrong_tag": "transact returned",
}
LAST = 11


def tally(data, p=0xC3, q=0x5A):
    for n, b in enumerate(data, 1):
        p = (p + b) & 255
        p = ((p << 3) | (p >> 5)) & 255
        q = ((q ^ p) + n) & 255
    return [p, q]


def setup(d):
    d.drive("RDY", 0)
    d.drive("ERR", 0)


def drop_ready(d):
    yield from d.sleep(700 if d.fault == "ready_long" else d.span(2, 100, 380))
    d.drive("RDY", 0)


def pulse(d):
    d.drive("ERR", 1)
    yield from d.sleep(d.span(182, 240, 298))
    d.drive("ERR", 0)


def receive(d):
    """Returns (bytes, complete). Ends at the last CK fall, or when CK has been silent for too long."""
    data, state, acc, n = [], 3, 0, 0
    yield from d.edge("CK", "rise")
    d.spawn(drop_ready(d))
    while True:
        new = 2 * d.level("L1") + d.level("L0")
        acc = (acc << 2 | (new - state - 1) % 4) & 255
        state = new
        n += 1
        if n % 4 == 0:
            data.append(acc)
        yield from d.edge("CK", "fall")
        if len(data) >= 2 and len(data) == 4 + (data[1] & 15):
            return data, True
        silence = {"early_cut": 450, "never_cut": None}.get(d.fault, d.span(600, 740, 880))
        if (yield from d.edge("CK", "rise", silence)) is None:
            return data, False


def answer(d, reply):
    yield from d.sleep(600 if d.fault == "late" else d.span(120, 250, 470))
    d.drive("L0", 0)
    d.drive("L1", 0)
    state = 0
    order = (0, 2, 4, 6) if d.fault == "symbol_order" else (6, 4, 2, 0)
    for b in reply:
        for s in order:
            state = (state + (b >> s & 3) + 1) % 4
            yield from d.edge("CK", "rise")
            yield from d.sleep(52 if d.fault == "slow_lane" else d.span(1, 12, 30))
            d.drive("L0", state & 1)
            d.drive("L1", state >> 1)
    yield from d.edge("CK", "fall")
    yield from d.sleep(200 if d.fault == "holds_lanes" else d.span(20, 60, 110))
    d.release("L0")
    d.release("L1")


def transact(d, txn, k):
    f = d.fault
    if f == "left_out" and k == LAST:
        return None

    def pair(v):
        return [v >> 8, v & 255] if f == "byte_order" else [v & 255, v >> 8]

    d.drive("RDY", 1)
    data, complete = yield from receive(d)
    if not complete:
        yield from pulse(d)
        return {"event": "cut", "tag": None, "data": [len(data)]}
    if tally(data[:-2]) != data[-2:]:
        if f == "answers_garbled":          # refuses it on the lanes instead of giving an ERR pulse
            reply = [txn["unit"] << 4 | 14, data[1] & 0xF0 | 1, 3]
            yield from answer(d, reply + tally(reply, *data[-2:]))
        yield from d.sleep(d.span(120, 250, 470))
        yield from pulse(d)
        return {"event": "garbled", "tag": None, "data": []}

    unit, kind, tag, body = data[0] >> 4, data[0] & 15, data[1] >> 4, data[2:-2]
    if unit != txn["unit"] and unit != 15 and f != "answers_foreign":
        return {"event": "foreign", "tag": None, "data": []}
    if unit == 15 and f != "answers_notice":
        return {"event": "notice", "tag": tag, "data": body}

    if kind == 1:
        valve, amount = body[0], body[1] | body[2] << 8
        left = txn["stock"] - amount
        if not txn["open"] >> valve & 1:
            event, out, code, load = "refused", [1], 14, [1]
        elif left < 0:
            event, out, code, load = "refused", [2], 14, [2]
        else:
            event, out, code, load = "dose", [valve, amount, left], 8, pair(left)
    elif kind == 2:
        i = body[0]
        event, out, code, load = "gauge", [i], 9, [i] + pair(txn["gauges"][i])
    elif kind == 6:
        event, out, code, load = "label", body, 10, []
    else:
        event, out, code, load = "refused", [3], 14, [3]

    reply = [txn["unit"] << 4 | code, tag << 4 | len(load)] + load
    chk = tally(reply) if f == "unchained" else tally(reply, *data[-2:])
    if f == "bad_check":
        chk[1] ^= 1
    yield from answer(d, reply + chk)
    return {"event": event, "tag": (tag + 1) % 16 if f == "wrong_tag" else tag, "data": out}
