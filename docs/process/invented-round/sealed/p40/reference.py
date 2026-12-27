"""A correct TARN dosing head, with planted faults."""

A = ("A0", "A1", "A2")
B = ("B0", "B1", "B2")
RING = (0b000, 0b001, 0b011, 0b010, 0b110, 0b111, 0b101, 0b100)
FENCE, OPEN, CLOSE = 5, 6, 7
LAG = 3             # the device sees the wires this much late
SETTLE = 8          # after the first change of a step, all its wires have changed
LAST = 11           # number of the last exchange

FAULTS = {
    "wrong_check": "wrong check digits",
    "late_reply": "did not start within 150 ticks",
    "slow_steps": "ticks long, allowed are 48 to 72",
    "digit_order": "wrong message bytes",
    "byte_order": "wrong message bytes",
    "skip_last": "RDY never went high",
    "answer_label": "must not be answered",
    "cut_ignored": "did not start within 150 ticks",
    "dry_accepted": "wrong message bytes",
    "no_homing": "did not return to rest",
    "ready_late": "RDY went low",
    "wrong_return": "transact returned a wrong value",
}


def setup(d):
    for n in B + ("RDY",):
        d.drive(n, 0)


def to_digits(d, data):
    shifts = (0, 2, 4, 6) if d.fault == "digit_order" else (6, 4, 2, 0)
    return [(b >> s) & 3 for b in data for s in shifts]


def parity(msg):
    """The twelve check bits as six digits."""
    bits = []
    for j in range(7, -1, -1):
        x = 0
        for i, b in enumerate(msg):
            x ^= (b >> ((j + 3 * i) % 8)) & 1
        bits.append(x)
    for r in (3, 2, 1, 0):
        x = 1
        for b in msg[r::4]:
            x ^= bin(b).count("1") & 1
        bits.append(x)
    return [2 * bits[i] + bits[i + 1] for i in range(0, 12, 2)]


def drop_ready(d, delay):
    yield from d.sleep(delay)
    d.drive("RDY", 0)


def receive(d):
    """Returns (advances, end of the request in real ticks, cut?)."""
    steps, pos = [], 0
    yield from d.change(A)
    d.spawn(drop_ready(d, 260 if d.fault == "ready_late" else d.span(1, 60, 180)))
    while True:
        seen = d.t
        yield from d.until(seen + SETTLE)
        new = RING.index(sum(d.level(n) << i for i, n in enumerate(A)))
        steps.append((new - pos) % 8)
        pos = new
        if steps[-1] == CLOSE:
            return steps, seen - LAG, False
        if (yield from d.change(A, seen + 200 - d.t)) is None:
            return steps, seen - LAG + 200, True


def decide(d, steps, cut, txn):
    """Returns (reply message or None, return value)."""
    def fault(reason, tag=0):
        return [0xE0 | tag, reason], {"result": "fault", "reason": reason}

    def two(v):
        v &= 0xFFFF
        return [v & 0xFF, v >> 8] if d.fault == "byte_order" else [v >> 8, v & 0xFF]

    if cut:
        return fault(1)
    n = len(steps) - 9                                  # digits of the message, if the shape is right
    if n < 4 or n > 40 or n % 4 or steps[0] != OPEN or steps[1 + n] != FENCE:
        return fault(2)
    ds, cs = [x - 1 for x in steps[1:1 + n]], [x - 1 for x in steps[2 + n:-1]]
    if max(ds + cs) > 3:
        return fault(2)
    msg = [ds[i] << 6 | ds[i + 1] << 4 | ds[i + 2] << 2 | ds[i + 3] for i in range(0, n, 4)]
    if parity(msg) != cs:
        return fault(3)
    kind, well, tag = msg[0] >> 5, (msg[0] >> 3) & 3, msg[0] & 7
    levels, cap = txn["levels"], txn["cap"]
    if kind not in (1, 2, 3, 4):
        return fault(4, tag)
    if kind == 1:
        if len(msg) != 1 or well:
            return fault(5, tag)
        return [msg[0], txn["state"]] + [b for v in levels for b in two(v)], {"result": "survey", "tag": tag}
    if kind == 2:
        if len(msg) != 1:
            return fault(5, tag)
        return [msg[0]] + two(levels[well]), {"result": "gauge", "tag": tag, "well": well}
    if kind == 4:
        if not 2 <= len(msg) <= 9:
            return fault(5, tag)
        return None, {"result": "label", "tag": tag, "well": well, "text": msg[1:]}
    if len(msg) != 4:
        return fault(5, tag)
    amount, rate = msg[1] << 8 | msg[2], msg[3]
    if not amount or not rate:
        return fault(5, tag)
    value = {"result": "dose", "tag": tag, "well": well, "amount": amount, "rate": rate}
    reason = 6 if amount > cap else 7 if amount > levels[well] and d.fault != "dry_accepted" else 0
    if reason:
        value.update(result="refused", reason=reason)
        return [0xE0 | tag, reason] + two(min(cap, levels[well])), value
    return [msg[0]] + two(levels[well] - amount), value


def put(d, pos):
    for i, n in enumerate(B):
        d.drive(n, (RING[pos] >> i) & 1)


def send(d, msg):
    check = parity(msg)
    if d.fault == "wrong_check":
        check[4] ^= 3                                   # R not inverted
        check[5] ^= 3
    pos = 0
    for adv in [OPEN] + [1 + x for x in to_digits(d, msg)] + [FENCE] + [1 + x for x in check] + [CLOSE]:
        pos = (pos + adv) % 8
        put(d, pos)
        if adv != CLOSE:
            yield from d.sleep(84 if d.fault == "slow_steps" else d.span(48, 60, 72))
    if pos and d.fault != "no_homing":
        yield from d.sleep(d.span(100, 120, 140))
        put(d, 0)


def transact(d, txn, k):
    if d.fault == "skip_last" and k == LAST:
        return {"result": "fault", "reason": 1}
    d.drive("RDY", 1)
    steps, end, cut = yield from receive(d)
    reply, value = decide(d, steps, cut, txn)
    if reply is None and d.fault == "answer_label":
        reply = [steps_head(steps)]
    if cut and d.fault == "cut_ignored":
        reply = None
    if reply is not None:
        # the end is known to within the spread of 4 ticks, so keep away from both limits
        yield from d.until(end + (190 if d.fault == "late_reply" else d.span(50, 95, 140)))
        yield from send(d, reply)
    for n in A:
        yield from d.wait(n, 0)
    if d.fault == "wrong_return" and "tag" in value:
        value["tag"] ^= 1
    return value


def steps_head(steps):
    return (steps[1] - 1) << 6 | (steps[2] - 1) << 4 | (steps[3] - 1) << 2 | (steps[4] - 1)
