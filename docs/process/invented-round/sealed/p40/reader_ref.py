"""TARN dosing head (device side), built from sheet.md alone.

Edge times below are ticks on the real wires. The device sees an input LAG ticks late, and a level given to
d.drive() at tick t is on the wire at tick t + 1.
"""

A = ("A0", "A1", "A2")
B = ("B0", "B1", "B2")
LAG = 3
SETTLE = 20         # a step is complete this long after its first edge (spread <= 4, next step >= 56)
CUT_AFTER = 200

RING = (0b000, 0b001, 0b011, 0b010, 0b110, 0b111, 0b101, 0b100)     # position -> wires 2, 1, 0
POSITION = {state: p for p, state in enumerate(RING)}

FENCE, OPEN, CLOSE = 5, 6, 7        # advances; digit x is the advance x + 1

SURVEY, GAUGE, DOSE, LABEL = 1, 2, 3, 4
R_CUT, R_SHAPE, R_CHECK, R_UNKNOWN, R_FORM, R_OVER, R_DRY = 1, 2, 3, 4, 5, 6, 7


# ---- coding ----
def to_digits(value, bits):
    return [value >> s & 3 for s in range(bits - 2, -1, -2)]


def check_digits(msg):
    d, r = 0, 0b1111
    for i, m in enumerate(msg):
        n = 3 * i % 8
        d ^= (m >> n | m << (8 - n)) & 0xFF
        if bin(m).count("1") & 1:
            r ^= 1 << (i % 4)
    return to_digits(d << 4 | r, 12)


def encode(msg):
    """Message bytes -> list of advances."""
    digits = [x for m in msg for x in to_digits(m, 8)]
    return [OPEN] + [x + 1 for x in digits] + [FENCE] + [x + 1 for x in check_digits(msg)] + [CLOSE]


def decode(advances):
    """Advances of a request that ended with CLOSE -> (message, reason or None)."""
    body, check = advances[1:-8], advances[-7:-1]
    if (len(advances) < 13 or advances[0] != OPEN or advances[-8] != FENCE or advances[-1] != CLOSE
            or len(body) % 4 or not 4 <= len(body) <= 40
            or any(a > 4 for a in body + check)):
        return None, R_SHAPE
    msg = []
    for i in range(0, len(body), 4):
        m = 0
        for a in body[i:i + 4]:
            m = m << 2 | (a - 1)
        msg.append(m)
    if [a - 1 for a in check] != check_digits(msg):
        return None, R_CHECK
    return msg, None


# ---- what the head decides ----
def word(value):
    return [value >> 8 & 0xFF, value & 0xFF]


def decide(advances, cut, state, levels, cap):
    """Returns (reply message or None, return value of transact)."""
    if cut:
        msg, reason = None, R_CUT
    else:
        msg, reason = decode(advances)
    if reason:
        return [0xE0, reason], {"result": "fault", "reason": reason}

    head, rest = msg[0], msg[1:]
    kind, well, tag = head >> 5, head >> 3 & 3, head & 7

    def fault(why):
        return [0xE0 | tag, why], {"result": "fault", "reason": why}

    if kind not in (SURVEY, GAUGE, DOSE, LABEL):
        return fault(R_UNKNOWN)

    if kind == SURVEY:
        if rest or well:
            return fault(R_FORM)
        return [head, state] + [b for v in levels for b in word(v)], {"result": "survey", "tag": tag}

    if kind == GAUGE:
        if rest:
            return fault(R_FORM)
        return [head] + word(levels[well]), {"result": "gauge", "tag": tag, "well": well}

    if kind == LABEL:
        if not 1 <= len(rest) <= 8:
            return fault(R_FORM)
        return None, {"result": "label", "tag": tag, "well": well, "text": rest}

    if len(rest) != 3:
        return fault(R_FORM)
    amount, rate = rest[0] << 8 | rest[1], rest[2]
    if not amount or not rate:
        return fault(R_FORM)
    values = {"tag": tag, "well": well, "amount": amount, "rate": rate}
    reason = R_OVER if amount > cap else R_DRY if amount > levels[well] else None
    if reason:
        return ([0xE0 | tag, reason] + word(min(cap, levels[well])),
                {"result": "refused", "reason": reason, **values})
    return [head] + word(levels[well] - amount), {"result": "dose", **values}


# ---- wires ----
def position_a(d):
    return POSITION[d.level("A2") << 2 | d.level("A1") << 1 | d.level("A0")]


def a_at_rest(d):
    while any(d.level(n) for n in A):
        yield from d.change(A)


def lower_ready(d, first_edge):
    yield from d.until(first_edge + d.span(0, 60, 200) - 1)
    d.drive("RDY", 0)


def receive(d):
    """Returns (advances, cut, tick of the end of the request)."""
    advances, pos = [], 0
    yield from d.change(A)
    d.spawn(lower_ready(d, d.t - LAG))
    while True:
        # here the first edge of a step has just been seen
        last = d.t - LAG
        settled = d.t + SETTLE
        while d.t < settled:
            if (yield from d.change(A, settled - d.t)) is None:
                break
            last = d.t - LAG
        new = position_a(d)
        advances.append((new - pos) % 8)
        pos = new
        if advances[-1] == CLOSE:
            return advances, False, last
        if (yield from d.change(A, last + CUT_AFTER + LAG - d.t)) is None:
            return advances, True, last + CUT_AFTER


def move_b(d, old, new, first):
    """Go from position old to new with the first edge at tick first. Returns the tick of the last edge."""
    diff = RING[old] ^ RING[new]
    wires = [i for i in range(3) if diff >> i & 1]
    d.rng.shuffle(wires)
    plan = sorted((0 if n == 0 else d.span(0, 0, 8), i) for n, i in enumerate(wires))
    for offset, i in plan:
        yield from d.until(first + offset - 1)
        d.drive(B[i], RING[new] >> i & 1)
    return first + plan[-1][0]


def send(d, msg, first):
    pos, last = 0, first
    advances = encode(msg)
    for n, a in enumerate(advances):
        if n:
            first += d.span(48, 60, 72)
        new = (pos + a) % 8
        last = yield from move_b(d, pos, new, first)
        pos = new
    if pos:
        last = yield from move_b(d, pos, 0, first + d.span(100, 120, 140))
    yield from d.until(last + 1)        # the last edge is on the wire now


# ---- interface of the bench ----
def setup(d):
    for n in B + ("RDY",):
        d.drive(n, 0)


def transact(d, txn, k):
    state, levels, cap = txn["state"], list(txn["levels"]), txn["cap"]
    yield from a_at_rest(d)
    d.drive("RDY", 1)

    advances, cut, end = yield from receive(d)
    reply, result = decide(advances, cut, state, levels, cap)
    if reply is not None:
        yield from send(d, reply, end + d.span(40, 95, 150))
    yield from a_at_rest(d)
    return result
