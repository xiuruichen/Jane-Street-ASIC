"""A correct CISTERN cartridge, with planted faults."""

FAULTS = {
    "check_seed": "the check of the reply",             # the reply's check starts from 90, not from the request's check
    "late_reply": "after the deadline",                 # the reply starts 20 ticks too late
    "slow_groups": "hinge edge",                        # hinge edges 312 ticks apart
    "short_mark": "the mark of the reply lasted",       # mark of 350 ticks
    "nibble_order": "in the body of the reply",         # highest nibble first
    "skip_last": "did not take place",                  # the last exchange is left out
    "answer_all": "must stay unanswered",               # replies to a NOTE to all
    "answer_damaged": "must stay unanswered",           # replies although the check is wrong
    "ignore_floor": "'verdict'",                        # grants less than the floor
    "book_unsealed": "transact returned",               # books the amount without a nod
    "book_unsealed_draw": "transact returned",          # the same mistake, for DRAW only
    "early_cut": "before the exchange was over",        # returns as soon as a hinge edge is missing
    "early_unsealed": "before the exchange was over",   # waits 150 ticks for the nod, not 240
    "early_sealed": "before the exchange was over",     # returns at the falling edge of the nod
    "count_cut": "'groups'",                           # counts the broken group too
    "ready_long": "RDY fell",                           # RDY stays high too long
}

LOOK, DRAW, FILL, NOTE = 1, 6, 9, 12
DONE, PART, DENY, HUH = 3, 5, 10, 12
LAST = 11


def setup(d):
    d.drive("RDY", 0)
    d.release("LINE")


def check_of(seed, nibbles):
    s = seed
    for i, n in enumerate(nibbles, 1):
        s += (5 * i - 2) * n
    return 240 - s % 241


def number(nibbles):
    return sum(n << (4 * i) for i, n in enumerate(nibbles))


def split(value, count):
    return [(value >> (4 * i)) & 15 for i in range(count)]


def put(d, level):
    if level:
        d.release("LINE")
    else:
        d.drive("LINE", 0)


def receive(d):
    """Called at the end of the mark. Returns (nibbles, True) or, after a cut, (whole groups, False)."""
    hinge = d.t
    got, total = [], 6
    while len(got) < total:
        n = 0
        for s in range(1, 5):
            yield from d.until(hinge + 60 * s + 30)
            n = 2 * n + d.level("LINE")
        edge = yield from d.edge("LINE", "any", 60)
        if edge is None:
            return got, False
        hinge = edge
        got.append(n)
        if len(got) == 4:
            total = 6 + 2 * n
    yield from d.until(hinge + 90)                      # inside the tail
    yield from d.wait("LINE", 1)
    return got, True


def send(d, nibbles):
    """Sends a reply, starting now."""
    put(d, 0)
    yield from d.sleep(350 if d.fault == "short_mark" else d.span(378, 390, 402))
    put(d, 1)
    hinge = d.t
    for n in nibbles:
        for s in range(1, 5):
            yield from d.until(hinge + 60 * s + d.span(-6, 0, 6))
            put(d, n >> (4 - s) & 1)
        yield from d.until(hinge + (312 if d.fault == "slow_groups" else 300 + d.span(-6, 0, 6)))
        put(d, 1 - (n & 1))
        hinge = d.t
    yield from d.until(hinge + 60 + d.span(-6, 0, 6))
    put(d, 0)
    yield from d.until(hinge + 120 + d.span(-6, 0, 6))
    put(d, 1)


def decide(d, txn, kind, body):
    """Returns verdict, moved, new stock and the numbers of the reply's body."""
    stock = txn["stock"]
    if kind == LOOK:
        return DONE, 0, stock, [stock, txn["lot"]]
    if kind == DRAW:
        want, floor = number(body[:4]), number(body[4:8])
        free = stock - txn["reserve"]
        if want <= free:
            verdict, moved = DONE, want
        elif floor <= free or d.fault == "ignore_floor":
            verdict, moved = PART, free
        else:
            verdict, moved = DENY, 0
        return verdict, moved, stock - moved, [moved, stock - moved]
    if kind == FILL:
        amount, room = number(body[:4]), txn["cap"] - stock
        verdict, moved = (DONE, amount) if amount <= room else (PART, room)
        return verdict, moved, stock + moved, [moved, stock + moved]
    if kind == NOTE:
        return DONE, 0, stock, []
    return HUH, 0, stock, []


def transact(d, txn, k):
    if d.fault == "skip_last" and k == LAST:
        return None
    d.drive("RDY", 1)
    yield from d.edge("LINE", "fall")
    # an edge is seen 3 ticks late and an output shows 1 tick later: 4 ticks to take off
    yield from d.sleep(340 if d.fault == "ready_long" else d.span(6, 100, 300) - 4)
    d.drive("RDY", 0)
    yield from d.edge("LINE", "rise")
    got, whole = yield from receive(d)
    if not whole:
        if d.fault != "early_cut":
            yield from d.sleep(400)
        return {"event": "cut", "groups": len(got) + (d.fault == "count_cut")}
    end = d.t

    to, kind, turn = got[:3]
    body, chk = got[4:-2], number(got[-2:])
    data = [number(body[i:i + 2]) for i in range(0, len(body), 2)] if kind == NOTE else []
    good = chk == check_of(90, got[:-2])
    if not good and d.fault != "answer_damaged":
        return {"event": "damaged"}
    if good and to == 15 and d.fault != "answer_all":
        return {"event": "heard", "turn": turn, "data": data}
    if good and to not in (txn["id"], 15):
        return {"event": "other", "to": to}

    verdict, moved, new, numbers = decide(d, txn, kind, body)
    reply = [txn["id"], verdict, turn, 2 * len(numbers)]
    for v in numbers:
        part = split(v, 4)
        reply += part[::-1] if d.fault == "nibble_order" else part
    reply += split(check_of(90 if d.fault == "check_seed" else chk, reply), 2)
    yield from d.until(end + (164 if d.fault == "late_reply" else d.span(72, 108, 144)) - 4)
    yield from send(d, reply)

    sealed = (yield from d.edge("LINE", "fall", 150 if d.fault == "early_unsealed" else 244)) is not None
    if sealed and d.fault != "early_sealed":
        yield from d.edge("LINE", "rise")
    booked = sealed or d.fault == "book_unsealed" or (d.fault == "book_unsealed_draw" and kind == DRAW)
    return {"event": "served", "kind": kind, "turn": turn, "verdict": verdict,
            "moved": moved if booked else 0, "stock": new if booked else txn["stock"],
            "sealed": int(sealed), "data": data}
