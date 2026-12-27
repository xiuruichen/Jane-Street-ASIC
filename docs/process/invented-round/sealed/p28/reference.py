"""A correct Hingewire device (sheet.md), with planted faults."""

FAULTS = {
    "wrong_check": "check field",               # check computed with a wrong salt
    "late_reaction": "within 480",              # reacts to an answer after the deadline
    "early_reaction": "too early",              # reacts to an answer before the minimum time
    "toggle_off": "toggle of cell",             # one toggle half a slot late
    "pair_order": "byte",                       # least significant pair first
    "volume_order": "byte 2",                   # low byte of the volume first
    "skip_last": "not carried out",             # last exchange is left out
    "answer_never": "after the exchange was over",      # seals a final refusal
    "five_tries": "after the exchange was over",        # one order too many
    "three_tries": "try 4",                     # gives up too soon
    "accept_stale": ", try",                    # does not compare the seq of the answer
    "stale_never": "order, try 2",              # does not compare the seq of a NEVER
    "unknown_as_never": "order, try 2",         # takes every verdict but 5 and 9 as NEVER
    "ignore_check": ", try",                    # uses damaged answers
    "sum_16_bit": "byte 0 of the seal",         # volume + reserve cut to 16 bits
    "wrong_tries": "returned",                  # returns the number of repeats, not of orders
}


def with_check(data, salt):
    c = (salt + sum((7 + 12 * i) * b for i, b in enumerate(data))) % 4093
    field = 4096 * len(data) + c
    return list(data) + [field >> 8, field & 255]


def send(d, data, salt, start):
    """Sends a frame, not before tick ``start``. Returns the tick at which its last edge was driven."""
    if d.fault == "wrong_check":
        salt += 1
    shifts = (0, 2, 4, 6) if d.fault == "pair_order" else (6, 4, 2, 0)
    pairs = [(b >> s) & 3 for b in with_check(data, salt) for s in shifts]
    yield from d.until(start)
    d.drive("ORD", 1)
    fall = d.t + d.span(312, 320, 328)
    yield from d.until(fall)
    d.drive("ORD", 0)
    level = 0
    for i, p in enumerate(pairs):
        off = 16 if d.fault == "toggle_off" and i == 5 else d.span(-8, 0, 8)
        yield from d.until(fall + 64 + 160 * i + 32 * (p + 1) + off)
        level ^= 1
        d.drive("ORD", level)
    return d.t


def receive(d):
    """Returns (bytes, tick at which the last edge was seen), or None if there is no answer."""
    if (yield from d.edge("ANS", "rise", 1000)) is None:
        return None
    fall = yield from d.edge("ANS", "fall")
    pairs, t = [], fall
    for i in range(24):
        t = yield from d.edge("ANS", "any")
        pairs.append(min(3, max(0, round((t - fall - 64 - 160 * i) / 32) - 1)))
    data = [pairs[i] << 6 | pairs[i + 1] << 4 | pairs[i + 2] << 2 | pairs[i + 3] for i in range(0, 24, 4)]
    return data, t


def reaction(d, seen):
    """Tick at which to drive ORD: an edge is seen 3 ticks late, and a drive is on the wire 1 tick later."""
    if d.fault == "late_reaction":
        return seen - 4 + 560
    if d.fault == "early_reaction":
        return seen - 4 + 60
    return seen - 4 + d.span(120, 300, 480)


def setup(d):
    d.drive("ORD", 0)


def transact(d, txn, k):
    def result(name, tries, ticket=None, stock=None, reason=None):
        if d.fault == "wrong_tries":
            tries -= 1
        return {"result": name, "tries": tries, "ticket": ticket, "stock": stock, "reason": reason}

    if d.fault == "skip_last" and k == 7:
        return result("lost", 4)
    seq, volume = txn["seq"], [txn["volume"] >> 8, txn["volume"] & 255]
    if d.fault == "volume_order":
        volume.reverse()
    limit = {"five_tries": 5, "three_tries": 3}.get(d.fault, 4)
    start = d.t
    for n in range(1, limit + 1):
        order = [txn["action"] << 4 | txn["channel"], seq << 4 | n] + volume + [txn["rate"]]
        last = yield from send(d, order, 1000, start)
        answer = yield from receive(d)
        if answer is None:
            start = last + d.span(1500, 1700, 1900)
            continue
        data, seen = answer
        start = reaction(d, seen)
        sound = data == with_check(data[:4], 2000) or d.fault == "ignore_check"
        verdict, stock = data[0] >> 4, data[2] << 8 | data[3]
        if data[0] & 15 != seq and d.fault != "accept_stale" and not (d.fault == "stale_never" and verdict == 14):
            sound = False
        if verdict not in (5, 9, 14):
            if d.fault == "unknown_as_never":
                verdict = 14
            else:
                sound = False
        if sound and verdict == 14:
            if d.fault == "answer_never":
                yield from send(d, [6 << 4 | seq, data[1]], 3000, start)
            return result("refused", n, None, stock, data[1])
        if sound and verdict == 5:
            need = txn["volume"] + txn["reserve"]
            if d.fault == "sum_16_bit":
                need &= 0xFFFF
            take = txn["action"] != 3 and stock >= need
            yield from send(d, [(12 if take else 6) << 4 | seq, data[1]], 3000, start)
            return result("taken" if take else "dropped", n, data[1], stock)
    return result("lost", 4)
