"""PLAIT sensor head, built from sheet.md alone. Interface: see softbench.py.

All times below are the ticks at which an edge is visible on the wire. A level driven at tick n is
visible at n + 1, so put() drives one tick early.
"""

WIRES = ("PLA", "PLB")
TYPES = {"reading": 0, "burst": 1, "alarm": 2, "beat": 3}
REST = 560
START_MAX = 100_000


def setup(d):
    for name in WIRES:
        d.drive(name, 0)
    d.mem["seq"] = 0
    d.mem["last"] = None        # last symbol edge of the exchange before


def bits(value, width):
    """Most significant bit first; negative values become two's complement."""
    return [(value >> i) & 1 for i in range(width - 1, -1, -1)]


def body_bits(txn, seq):
    kind = txn["type"]
    out = bits(TYPES[kind], 2) + bits(seq, 3) + bits(txn["station"], 5)
    if kind == "reading":
        out += bits(txn["channel"], 4) + bits(txn["value"], 12)
    elif kind == "burst":
        samples = txn["samples"]
        out += bits(txn["channel"], 3) + bits(len(samples) - 1, 3)
        before = 0
        for sample in samples:
            out += bits((sample - before) % 256, 8)
            before = sample
    elif kind == "alarm":
        out += bits(txn["code"], 6) + bits(txn["severity"], 2)
    else:
        out += bits(txn["uptime"], 16) + bits(txn["supply"], 8)
    return out


def check_bits(body):
    p = [sum(body[j::7]) % 2 for j in range(7)]
    q = [1 - sum(body[j::5]) % 2 for j in range(5)]
    out = []
    for j in range(5):
        out += [p[j], q[j]]
    return out + [p[5], p[6]]


def put(d, name, level, tick):
    yield from d.until(tick - 1)
    d.drive(name, level)


def frame(d, stream, lead, start):
    """Send one frame whose first opening edge is at tick start. Returns the tick of the last symbol edge."""
    level = [0, 0]
    wire, t = lead, start
    level[wire] = 1
    yield from put(d, WIRES[wire], 1, t)

    wire = 1 - lead
    t += d.span(150, 160, 170)                                      # MARK
    level[wire] = 1
    yield from put(d, WIRES[wire], 1, t)

    for i in range(0, len(stream), 2):
        x, y = stream[i], stream[i + 1]
        wire ^= x
        t += d.span(90, 100, 110) if y else d.span(52, 60, 68)      # LONG, SHORT
        level[wire] ^= 1
        yield from put(d, WIRES[wire], level[wire], t)

    # CLOSE holds for each closing edge, SKEW between them; either wire may be the first
    one = d.span(150, 160, 170)
    two = d.span(max(150, one - 10), one, min(170, one + 10))
    for after, w in sorted([(one, 0), (two, 1)]):
        if level[w]:
            yield from put(d, WIRES[w], 0, t + after)
    yield from d.until(t + max(one, two) + 1)                       # the last edge is on the wire now
    return t


def transact(d, txn, k):
    called = d.t
    seq = d.mem["seq"]
    d.mem["seq"] = (seq + 1) % 8

    body = body_bits(txn, seq)
    chk = check_bits(body)
    stream = body + chk

    # START is counted from the call, REST from the last symbol edge before; both must hold
    first = called + 1
    if d.mem["last"] is not None:
        first = max(first, d.mem["last"] + REST)
    start = d.span(first, first, called + START_MAX)

    last = yield from frame(d, stream, 0, start)
    if txn["type"] == "alarm" and txn["severity"] >= 2:
        last = yield from frame(d, stream, 1, last + d.span(560, 600, 640))     # COPY
    d.mem["last"] = last

    return {"seq": seq, "check": int("".join(map(str, chk)), 2)}
