"""PINCER dosing controller (the device), built from sheet.md alone.

All tick values below are ticks on the wire. The bench shows an edge to the device LAG ticks late, and a level
that the device drives at tick t is on the wire at t + 1; edge_at() and put() correct for this.
"""

LAG = 3                      # the device sees each wire this many ticks late (softbench.py)
ORDER_BITS, ANSWER_BITS = 40, 32
LEVEL = 3                    # order kind
TAKEN, BUSY, GARBLED, NEVER = range(4)

SAMPLE = 40                  # TELL is valid from 20 to at least 60 ticks after a BEAT edge: read it in the middle
SILENT_AFTER = 2000          # an answer starts at most 1500 ticks after the order; the pulse is due from 2300 on
PULSE = {"SEAL": (100, 120, 140), "AGAIN": (210, 240, 270), "DROP": (320, 360, 400)}

# Line P allows 0 to 120000. That is a deadline, not a tolerance: using all of it could use up the run's tick limit.
START = (1, 600, 3000)


# ---- frames ----
def to_bits(value, width):
    return [value >> (width - 1 - i) & 1 for i in range(width)]


def to_int(bits):
    n = 0
    for b in bits:
        n = n << 1 | b
    return n


def check_bits(body):
    stair, band = [0] * 5, [1] * 3           # even groups, odd groups
    for i, b in enumerate(body):
        r = i // 5
        stair[(i + 2 * r) % 5] ^= b
        band[r % 3] ^= b
    return stair + band


def order_frame(txn, attempt):
    body = (to_bits(txn["kind"], 2) + to_bits(attempt, 2) + to_bits(txn["head"], 4)
            + to_bits(txn["amount"], 14) + to_bits(txn["rate"], 10))
    return body + check_bits(body)


def read_answer(bits, txn, attempt):
    """(verdict, value) of a usable answer, else None."""
    if bits is None or check_bits(bits[:24]) != bits[24:]:
        return None
    if to_int(bits[2:4]) != attempt or to_int(bits[4:8]) != txn["head"]:
        return None
    return to_int(bits[0:2]), to_int(bits[8:24])


# ---- wires ----
def put(d, name, level, tick):
    """Drive a wire so that the level is on it at this tick. Returns the tick at which it really is."""
    yield from d.until(tick - 1)
    d.drive(name, level)
    return d.t + 1


def edge_at(d, which, timeout=None):
    """Tick on the wire of the next BEAT edge, or None."""
    t = yield from d.edge("BEAT", which, timeout)
    return None if t is None else t - LAG


def send_order(d, bits):
    """Returns the tick of the last BEAT fall."""
    n = len(bits)
    t = None
    for j in range(n // 2):
        for which, bit in (("rise", bits[j]), ("fall", bits[n - 1 - j])):
            t = yield from edge_at(d, which)
            yield from put(d, "ORD", bit, t + d.span(LAG + 1, 12, 24))           # line F
    yield from put(d, "ORD", 0, t + d.span(60, 90, 120))                         # line G
    return t


def receive_answer(d, order_end):
    """Returns (bits, tick of the last BEAT fall), or (None, None) if the head is silent."""
    n = ANSWER_BITS
    bits = [0] * n
    t = None
    for j in range(n // 2):
        for which, i in (("rise", j), ("fall", n - 1 - j)):
            first = t is None
            t = yield from edge_at(d, which, order_end + SILENT_AFTER - d.t if first else None)
            if t is None:
                return None, None
            yield from d.until(t + LAG + SAMPLE)       # d.level then shows the wire at t + SAMPLE
            bits[i] = d.level("TELL")
    return bits, t


def close(d, pulse, tick):
    """Closing pulse (or none) at this tick, then CALL falls. Returns the tick of the CALL fall."""
    if pulse is not None:
        rise = yield from put(d, "ORD", 1, tick)
        fall = yield from put(d, "ORD", 0, rise + d.span(*PULSE[pulse]))         # lines J, K, L
        tick = fall + d.span(40, 60, 80)                                         # line M
    return (yield from put(d, "CALL", 0, tick))


# ---- interface of the bench ----
def setup(d):
    d.drive("CALL", 0)
    d.drive("ORD", 0)


def judge_answer(answer, txn, attempt):
    """Section 7. Returns (closing pulse, result or None for another try, value, pause)."""
    verdict, value = answer if answer is not None else (None, None)
    if verdict == NEVER:
        return None, "refused", value, 0
    if verdict == TAKEN:
        if txn["kind"] == LEVEL or value >= txn["floor"]:
            return "SEAL", "sealed", value, 0
        return "DROP", "low", value, 0
    if attempt == 2:
        return "DROP", "failed", None, 0
    return "AGAIN", None, None, 600 + (200 * value if verdict == BUSY else 0)


def transact(d, txn, k):
    rise = d.t + d.span(*START)                                                  # line P
    if "call_fall" in d.mem:
        rise = max(rise, d.mem["call_fall"] + 500)                               # line O
    for attempt in range(3):
        yield from put(d, "CALL", 1, rise)
        order_end = yield from send_order(d, order_frame(txn, attempt))
        bits, answer_end = yield from receive_answer(d, order_end)
        pulse, result, value, pause = judge_answer(read_answer(bits, txn, attempt), txn, attempt)
        if bits is None:
            tick = order_end + d.span(2300, 2400, 2500)                          # line I
        else:
            tick = answer_end + d.span(100, 200, 420)                            # line H
        fall = yield from close(d, pulse, tick)
        d.mem["call_fall"] = fall
        if result is not None:
            yield from d.until(fall + 1)                                         # CALL is really down
            return {"result": result, "tries": attempt + 1, "value": value}
        rise = fall + d.span(pause - 100, pause, pause + 100)                    # line N
