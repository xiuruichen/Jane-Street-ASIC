"""A correct HAGGLE controller, with planted faults. The rules are in sheet.md."""

FAULTS = {
    "bad_parity": "parity",
    "late_reaction": "deadline",
    "short_setup": "not steady from 30 ticks before",
    "early_step": "too early",
    "dibit_order": "lowest dibit first",
    "skip_last": "never took place",
    "answer_shut": "after SHUT",
    "wrong_return": "returned",
    "no_deal": "DEAL was not high",
    "ignore_grade": "DEAL went high",
    "deal_pulse": "DEAL did not stay high",
    "lanes_held": "left to the pump",
}

LAG = 3
LANES = ("LA", "LB", "LC")
SYMBOLS = {0: ("LA",), 1: ("LB",), 2: ("LC",), 3: ("LA", "LB"), "HEAD": ("LB", "LC"), "TAIL": ("LA", "LC")}
MEANING = {v: k for k, v in SYMBOLS.items()}
BODY = {1: 9, 2: 5, 3: 15}          # dibits in the body of the pump's messages, by kind


class Link:
    """ref: tick of the last GOT edge (or of the rise of OPEN); level: of STEP after the last step"""

    def __init__(self, ref):
        self.ref, self.level = ref, 0


def setup(d):
    for n in ("OPEN", "STEP", "DEAL"):
        d.drive(n, 0)
    for n in LANES:
        d.release(n)


def split(d, value, bits):
    out = [value >> i & 3 for i in range(0, bits, 2)]
    return out[::-1] if d.fault == "dibit_order" else out


def join(part):
    return sum(x << 2 * i for i, x in enumerate(part))


def parity(body):
    p = [0, 0, 0, 1]
    for j in range(2 * len(body)):
        b = body[j // 2] >> (j % 2) & 1
        p[j % 3] ^= b
        p[3] ^= b & (j // 3 % 2)
    return [p[0] + 2 * p[1], p[2] + 2 * p[3]]


def put(d, sym):
    low = SYMBOLS[sym] if sym is not None else ()
    for n in LANES:
        if n in low:
            d.drive(n, 0)
        else:
            d.release(n)


def step(d, s, gap):
    """Change STEP ``gap`` ticks after s.ref and wait for the answer."""
    yield from d.until(s.ref + gap - 1)         # a change is on the wire one tick after drive()
    s.level ^= 1
    d.drive("STEP", s.level)
    yield from d.wait("GOT", s.level)
    s.ref = d.t - LAG


def talk(d, s, body, first=False):
    check = parity(body)
    if d.fault == "bad_parity":
        check[1] ^= 2
    for i, sym in enumerate(["HEAD"] + body + check + ["TAIL"]):
        gap = d.span(64, 100, 390) if first and i == 0 else d.span(44, 90, 390)
        if d.fault == "short_setup" and i == 3:
            yield from d.until(s.ref + gap - 11)
        put(d, sym)
        yield from step(d, s, gap)


def listen(d, s):
    """Returns the body of the pump's message."""
    if d.fault != "lanes_held":
        put(d, None)
    got, size = [], 5
    while len(got) < size:
        gap = d.span(44, 90, 390)
        if d.fault == "early_step" and len(got) == 3:
            gap = 24
        yield from step(d, s, gap)
        got.append(MEANING.get(tuple(n for n in LANES if d.level(n) == 0)))
        if len(got) == 2:
            size = BODY.get(got[1], 2) + 4
    return got[1:-3]


def close(d, s, gap):
    yield from d.until(s.ref + gap - 1)
    d.drive("OPEN", 0)
    end = d.t + 1
    yield from d.until(end + d.span(0, 10, 34) - 1)
    d.drive("STEP", 0)
    d.drive("DEAL", 0)
    put(d, None)
    yield from d.until(end + 320)


def drop_deal(d, tick):
    """Planted fault: DEAL falls at ``tick``, while the handover step still waits for GOT."""
    yield from d.until(tick - 1)
    d.drive("DEAL", 0)


def transact(d, txn, k):
    if d.fault == "skip_last" and k == 8:
        return {"result": "shut", "wait": 0}
    d.drive("OPEN", 1)
    s = Link(d.t + 1)
    yield from d.sleep(d.span(2, 10, 20))
    yield from talk(d, s, [1] + split(d, txn["bay"], 6) + split(d, txn["want"], 12), first=True)

    body = yield from listen(d, s)
    react = 190 if d.fault == "late_reaction" else d.span(44, 90, 144)
    if body[0] == 2:
        if d.fault == "answer_shut":
            yield from step(d, s, react)
            yield from talk(d, s, [3, 0])
        yield from close(d, s, react)
        return {"result": "shut", "wait": join(body[1:5])}

    offer, grade = join(body[1:7]), join(body[7:9])
    reason = (1 if offer < txn["least"] else 0) + (2 if grade < txn["grade"] else 0)
    if d.fault == "ignore_grade" and reason == 2:
        reason = 0
    if reason == 0 and d.fault != "no_deal":
        yield from d.sleep(d.span(1, 4, 16))
        d.drive("DEAL", 1)
        if d.fault == "deal_pulse":
            d.spawn(drop_deal(d, s.ref + react + 10))
    yield from step(d, s, react)
    if reason:
        yield from talk(d, s, [3, reason])
        yield from close(d, s, d.span(44, 90, 390))
        return {"result": "passed", "reason": reason, "offer": offer, "grade": grade}

    amount = min(txn["want"], offer)
    yield from talk(d, s, [2] + split(d, amount, 12))
    body = yield from listen(d, s)
    yield from close(d, s, d.span(44, 90, 144))
    lot, left = join(body[1:9]), join(body[9:15])
    if d.fault == "wrong_return":
        left ^= 1
    return {"result": "taken", "amount": amount, "offer": offer, "grade": grade, "lot": lot, "left": left}
