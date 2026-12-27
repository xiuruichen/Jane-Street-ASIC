"""LARDER cartridge (the device), built from sheet.md alone.

Times on the sheet are between edges on the wires. The device sees an edge SEEN ticks after it happened, and what it
drives is on the wire OWN tick after the call. Both are taken into account, so offsets below are true wire times.
"""

SEEN = 3            # an edge on a wire is seen this much later
OWN = 1             # a driven level is on the wire this much later
SOONEST = SEEN + OWN    # quickest possible reaction, wire edge to wire edge
SETTLE = 30         # least time from A and B settled to ECHO

KINDS = ("LOOK", "DRAW", "TELL")


def setup(d):
    d.drive("ECHO", 0)
    d.drive("READY", 0)
    d.release("A")
    d.release("B")


# ---- digits, numbers, check ----
def to_digits(value, count):
    """Base 3, least significant digit first."""
    out = []
    for _ in range(count):
        out.append(value % 3)
        value //= 3
    return out


def from_digits(digits):
    return sum(x * 3 ** i for i, x in enumerate(digits))


def run_sum(s, digits):
    for x in digits:
        s = (2 * s + x + 1) % 27
    return s


# ---- wires ----
def read_digit(d):
    pair = (d.level("A"), d.level("B"))
    if pair == (1, 1):
        raise RuntimeError("blank on A and B in a request step at tick %d" % d.t)
    return {(0, 1): 0, (1, 0): 1, (0, 0): 2}[pair]


def put(d, digit):
    """Put a digit on A and B; None lets go of both (blank)."""
    for name, low in (("A", digit in (0, 2)), ("B", digit in (1, 2))):
        if low:
            d.drive(name, 0)
        else:
            d.release(name)


def next_step(d):
    """Wait for the next STEP edge. Returns the tick at which it was on the wire."""
    return (yield from d.edge("STEP")) - SEEN


def at(d, edge, offset):
    """Wait so that what is driven next is on the wire ``offset`` ticks after ``edge`` (or as soon as possible)."""
    yield from d.until(edge + offset - OWN)


def echo_time(d, n):
    return d.span(0, 200, 480) if n == 11 else d.span(0, 60, 240)


def acknowledge(d, n, edge):
    """ECHO only: steps 1 to 10, and 11 and 12 after TELL."""
    yield from at(d, edge, echo_time(d, n))
    d.drive("ECHO", n % 2)


def answer(d, n, edge, digit):
    """Steps 11 to 20 of LOOK and DRAW: first A and B, then ECHO."""
    echo = max(echo_time(d, n), SOONEST + SETTLE)
    most = echo - SOONEST
    settle = d.span(SETTLE, min(40, most), most)
    yield from at(d, edge, echo - settle)
    put(d, digit)
    yield from at(d, edge, echo)
    d.drive("ECHO", n % 2)


def drop_ready(d, edge, offset):
    yield from at(d, edge, offset)
    d.drive("READY", 0)


# ---- meaning ----
def decide(kind, slot, number, stock, reserve):
    """Returns (verdict, value)."""
    have = stock[slot]
    if kind == "LOOK":
        return (0 if have > number else 1 if have == number else 2), have
    free = max(0, have - reserve)
    if number <= free:
        return 0, number
    if free > 0:
        return 1, free
    return 2, 0


def transact(d, txn, k):
    stock, reserve = list(txn["stock"]), txn["reserve"]
    d.drive("READY", 1)

    got = []
    for n in range(1, 11):
        edge = yield from next_step(d)
        got.append(read_digit(d))
        if n == 1:
            # READY may fall later than the ECHO edge, even during later steps, so it runs beside the exchange
            d.spawn(drop_ready(d, edge, d.span(0, 20, 240)))
        yield from acknowledge(d, n, edge)

    kind, slot, number = KINDS[got[0]], got[1], from_digits(got[2:7])
    verdict = value = None

    if kind == "TELL":
        for n in (11, 12):
            edge = yield from next_step(d)
            yield from acknowledge(d, n, edge)
    else:
        verdict, value = decide(kind, slot, number, stock, reserve)
        reply = [verdict] + to_digits(value, 5)
        reply += to_digits(26 - run_sum(run_sum(7, got[:7]), reply), 3)
        for n, digit in enumerate(reply + [None], 11):      # None: the farewell, step 20
            edge = yield from next_step(d)
            yield from answer(d, n, edge, digit)

    yield from d.sleep(OWN)         # return only when the last ECHO edge is on the wire
    return {"kind": kind, "slot": slot, "number": number, "verdict": verdict, "value": value}
