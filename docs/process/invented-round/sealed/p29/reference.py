"""Carousel Link: a correct dosing head, with planted faults."""

LAG = 3             # the device sees an edge this many ticks late
LAST = 11           # number of the last exchange
WIDTHS = ((50, 60, 70), (90, 100, 110), (130, 140, 150))

FAULTS = {
    "wrong_check": "check field",
    "late_reply": "within 480 ticks",
    "wide_interval": "outside the limits",
    "bit_order": "wrong reply bytes",
    "byte_order": "contents before CHECK",
    "last_left_out": "did not take place",
    "answers_notice": "must not be answered",
    "answers_damaged": "must not be answered",
    "answers_broken": "must not be answered",
    "wrong_tag_returned": "transact returned tag",
    "broken_as_damaged": "transact returned status",
    "holds_line": "did not let go",
    "answers_other_head": "must not be answered",
    "refuses_exact_limit": "wrong reply bytes",
    "pulse_after_reply": "after the closing mark",
    "ready_late": "READY did not go low",
}


def setup(d):
    d.drive("READY", 0)


def total(body, start):
    weight = 37
    for b in body:
        start += weight * b
        weight += 22
    return 65535 - (start & 65535)


def lower_ready(d):
    yield from d.sleep(700 if d.fault == "ready_late" else d.span(1, 40, 390))
    d.drive("READY", 0)


def receive(d):
    """Returns (bytes or None if broken off, tick at which the last edge was seen)."""
    prev = d.t
    last, count, bits = 2, 0, []
    while True:
        t = yield from d.edge("LINE", "any", 200)
        if t is None:
            return None, d.t
        width, prev = t - prev, t
        c = 0 if width < 80 else 1 if width < 120 else 2
        count += 1
        if count > 2:
            if c == last:
                break
            bits.append(0 if c == (last + 1) % 3 else 1)
        last = c
    out = []
    for i in range(0, len(bits), 8):
        v = 0
        for b in bits[i:i + 8]:
            v = 2 * v + b
        out.append(v)
    return out, prev


def send(d, data):
    seq, c = [2, 2], 2
    for byte in data:
        for i in range(8):
            bit = byte >> (i if d.fault == "bit_order" else 7 - i) & 1
            c = (c + 1 + bit) % 3
            seq.append(c)
    seq.append(c)
    level = 0
    d.drive("LINE", 0)
    for c in seq:
        extra = 35 if d.fault == "wide_interval" and c == 2 else 0
        yield from d.sleep(d.span(*WIDTHS[c]) + extra)
        level ^= 1
        d.drive("LINE", level)
    if d.fault == "pulse_after_reply":
        yield from d.sleep(10)
        d.drive("LINE", 0)
        yield from d.sleep(30)
    else:
        yield from d.sleep(200 if d.fault == "holds_line" else d.span(20, 40, 60))
    d.release("LINE")
    yield from d.sleep(10)


def decide(d, txn, kind, data):
    """Returns (answer code, value or None)."""
    if kind == 1:
        if len(data) != 1:
            return 4, None
        if data[0] > 3:
            return 2, None
        return 0, txn["gauges"][data[0]]
    if kind == 2:
        if len(data) != 3:
            return 4, None
        if data[0] >= txn["valves"]:
            return 2, None
        amount = data[1] | data[2] << 8
        if amount > txn["limit"] or (d.fault == "refuses_exact_limit" and amount == txn["limit"]):
            return 3, None
        return 0, txn["limit"] - amount
    return 1, None


def answer(d, seen, head, code, tag, value, request_check):
    body = [head << 4 | code, tag]
    if value is not None:
        pair = [value & 255, value >> 8]
        body += pair[::-1] if d.fault == "byte_order" else pair
    c = total(body, request_check)
    if d.fault == "wrong_check":
        c ^= 1
    wait = 700 if d.fault == "late_reply" else d.span(120, 300, 480)
    yield from d.until(seen - LAG + wait - 1)       # a drive shows on the wire one tick later
    yield from send(d, body + [c & 255, c >> 8])


def transact(d, txn, k):
    nothing = {"status": "broken", "kind": None, "tag": None, "data": [], "answer": None}
    if d.fault == "last_left_out" and k == LAST:
        return nothing
    yield from d.sleep(d.span(800, 2000, 5000))     # the values are handed over
    d.drive("READY", 1)
    yield from d.edge("LINE", "fall")
    d.spawn(lower_ready(d))
    data, seen = yield from receive(d)

    if data is None:
        yield from d.wait("LINE", 1)
        if d.fault == "answers_broken":
            yield from answer(d, d.t, txn["head"], 1, 0, None, 0)
        yield from d.sleep(400)
        if d.fault == "broken_as_damaged":
            nothing["status"] = "damaged"
        return nothing

    body, received = data[:-2], data[-2] | data[-1] << 8
    if total(body, 11000) != received:
        if d.fault == "answers_damaged":
            yield from answer(d, seen, txn["head"], 1, body[1], None, received)
        yield from d.sleep(400)
        nothing["status"] = "damaged"
        return nothing

    head, kind, tag, args = body[0] >> 4, body[0] & 15, body[1], body[2:]
    result = {"status": "answered", "kind": kind, "tag": tag, "data": args, "answer": None}
    if d.fault == "wrong_tag_returned":
        result["tag"] = tag ^ 1
    if head == 15 or (head == txn["head"] and kind == 3):
        result["status"] = "noted"
        if d.fault == "answers_notice":
            yield from answer(d, seen, txn["head"], 1, tag, None, received)
        yield from d.sleep(400)
        return result
    if head != txn["head"]:
        result["status"] = "other"
        if d.fault == "answers_other_head":
            yield from answer(d, seen, txn["head"], 1, tag, None, received)
        yield from d.sleep(400)
        return result

    code, value = decide(d, txn, kind, args)
    result["answer"] = code
    yield from answer(d, seen, txn["head"], code, tag, value, received)
    return result
