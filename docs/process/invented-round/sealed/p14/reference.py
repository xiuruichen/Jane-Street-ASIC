"""A correct SPINDLE cartridge, with planted faults."""

FAULTS = {
    "wrong_check": "check field",               # last bit of Q inverted
    "check_not_chained": "check field",         # check of the reply starts with the constants of a call
    "late_reply": "within 480 ticks",
    "early_reply": "earlier than 120",
    "short_interval": "neither S, M nor L",     # S lasts 44 ticks
    "bit_order": "wrong reply",                 # most significant bit first
    "byte_order": "wrong reply",                # low byte first in numbers of two bytes
    "ignores_reserve": "wrong reply",           # gives away the reserve too
    "no_wrap": "wrong reply",                   # PEEK stays at label[7] instead of going on with label[0]
    "answers_tell": "must not be answered",
    "skips_last": "never carried out",
    "ready_too_long": "RDY did not go low",     # RDY falls only after the call
    "returns_early_tell": "transact returned before the last rising edge of the call",      # in the closing mark
    "returns_early_reply": "transact returned before the last rising edge of the reply",    # in the closing mark
    "wrong_return": "transact returned",       # reports the amount asked for as granted
}

LAG = 3
LENGTHS = (60, 100, 140)
WHO, TAKE, PEEK, TELL = range(4)


def rotl(v, n):
    return ((v << n) | (v >> (8 - n))) & 255


def seal(data, p, q):
    for b in data:
        p = rotl((p + b) & 255, 3)
        q = rotl(q ^ p, 1)
    return [p, q]


def setup(d):
    d.drive("RDY", 0)
    d.release("LINE")


def receive(d):
    """Returns the bytes of a call and the tick of its last edge on the wire."""
    last = yield from d.edge("LINE", "fall")
    if d.fault != "ready_too_long":
        yield from d.sleep(d.span(10, 196, 270))        # still inside the opening mark
        d.drive("RDY", 0)
    last = yield from d.edge("LINE", "rise")
    last = yield from d.edge("LINE", "fall")            # end of the reference interval
    at, bits = 1, []
    while True:
        hasty = d.fault == "returns_early_tell" and bits[:2] == [1, 1]      # kind 3 is TELL
        t = yield from d.edge("LINE", "any", 160 if hasty else None)
        if t is None:
            break                                       # the fault: does not wait for the end of the closing mark
        width, last = t - last, t
        if width >= 170:
            break
        x = 0 if width < 80 else 1 if width < 120 else 2
        bits.append(0 if (x - at) % 3 == 1 else 1)
        at = x
    d.drive("RDY", 0)
    data = [sum(b << j for j, b in enumerate(bits[i:i + 8])) for i in range(0, len(bits), 8)]
    return data, last - LAG


def send(d, data):
    def around(nominal):
        return d.span(nominal - 6, nominal, nominal + 6)

    d.drive("LINE", 0)
    yield from d.sleep(around(300))
    d.release("LINE")
    yield from d.sleep(around(100))
    at, low = 1, True
    for b in data:
        for i in range(8):
            bit = b >> (7 - i if d.fault == "bit_order" else i) & 1
            at = (at + (2 if bit else 1)) % 3
            if low:
                d.drive("LINE", 0)
            else:
                d.release("LINE")
            low = not low
            if d.fault == "short_interval" and at == 0:
                yield from d.sleep(44)
            else:
                yield from d.sleep(around(LENGTHS[at]))
    d.drive("LINE", 0)
    if d.fault == "returns_early_reply":
        d.spawn(finish(d, around(200)))                 # the fault: does not wait for the closing mark
    else:
        yield from finish(d, around(200))


def finish(d, width):
    yield from d.sleep(width)
    d.release("LINE")


def two(d, v):
    return [v & 255, v >> 8] if d.fault == "byte_order" else [v >> 8, v & 255]


def transact(d, txn, k):
    if d.fault == "skips_last" and k == 9:
        return {"kind": "who", "tag": 0}
    d.drive("RDY", 1)
    call, end = yield from receive(d)
    head, body, sealed = call[0], call[1:-2], call[-2:]
    kind, tag = head & 3, head >> 2
    if kind == WHO:
        answer = two(d, txn["lot"]) + [txn["model"]]
        result = {"kind": "who", "tag": tag}
    elif kind == TAKE:
        asked = body[0] << 8 | body[1]
        reserve = 0 if d.fault == "ignores_reserve" else txn["reserve"]
        granted = min(asked, max(0, txn["stock"] - reserve))
        answer = two(d, granted) + two(d, txn["stock"] - granted)
        result = {"kind": "take", "tag": tag, "asked": asked,
                  "granted": asked if d.fault == "wrong_return" else granted}
    elif kind == PEEK:
        first, count = body[0] & 15, body[0] >> 4
        if d.fault == "no_wrap":
            answer = [txn["label"][min(7, first + i)] for i in range(count)]
        else:
            answer = [txn["label"][(first + i) % 8] for i in range(count)]
        result = {"kind": "peek", "tag": tag, "first": first, "count": count}
    else:
        answer = []
        result = {"kind": "tell", "tag": tag, "text": body}
        if d.fault != "answers_tell":
            return result
    reply = [head ^ 255] + answer
    p, q = (0x5A, 0xC3) if d.fault == "check_not_chained" else sealed
    reply += seal(reply, p, q)
    if d.fault == "wrong_check":
        reply[-1] ^= 1
    delay = 560 if d.fault == "late_reply" else 60 if d.fault == "early_reply" else d.span(126, 300, 474)
    yield from d.until(end + delay - 1)                 # the edge comes one tick after drive()
    yield from send(d, reply)
    yield from d.sleep(10)
    return result
