"""HAGGLE load controller (the device), built from sheet.md alone. Interface: see softbench.py.

Bench timing: a level set at tick T is on the wire at T + 1, and an edge at tick E is seen at E + LAG.
All ticks named fall, rise or start below are ticks on the wire.
"""

LINE = "LINE"
CELL = 60
LAG = 3             # the device sees the wire this many ticks late
OUT = 1             # a level set now is on the wire this many ticks later
SILENT = 730        # the sheet demands at least 700 and allows somewhat more

REACTION = (40, 90, 150)

ASK, TAKE, DROP, AGAIN = 0x1, 0x2, 0x4, 0x7
OFFER, DENY, SEAL = 0x8, 0xB, 0xD

START = (0, 0, 0, 0, 1, 1)
TRIPLET = {0: (0, 1, 1), 1: (0, 0, 1), 2: (1, 0, 1), 3: (1, 1, 0)}
PAIR = {v: k for k, v in TRIPLET.items()}
HUB_BYTES = 6


def check_bytes(body):
    """C0 and C1 for the 2 or 4 bytes before the check (section 6)."""
    nib = [n for b in body for n in (b >> 4, b & 15)]
    nib += [0] * (8 - len(nib))
    rows = up = down = 0
    for r, n in enumerate(nib):
        if bin(n).count("1") % 2 == 0:
            rows |= 1 << r
        for j in range(4):
            up ^= (n >> ((j + r) % 4) & 1) << j
            down ^= (n >> ((j - r) % 4) & 1) << j
    return [rows, up << 4 | (down ^ 15)]


def to_cells(body):
    cells = list(START)
    for b in list(body) + check_bytes(body):
        for shift in (6, 4, 2, 0):
            cells += TRIPLET[b >> shift & 3]
    return cells + [0]


def from_cells(cells):
    """The four bytes before the check, or None if the message is damaged."""
    data = []
    for i in range(0, len(cells), 12):
        b = 0
        for j in range(i, i + 12, 3):
            pair = PAIR.get(tuple(cells[j:j + 3]))
            if pair is None:
                return None
            b = b << 2 | pair
        data.append(b)
    return data[:-2] if check_bytes(data[:-2]) == data[-2:] else None


def send(d, start, body):
    """Send a message whose first falling edge is at tick ``start``. Returns the tick of its last rising edge."""
    start = max(start, d.t + OUT)
    cells = to_cells(body) + [1]            # after the tail the line is let go
    yield from d.until(start - OUT)
    d.drive(LINE, 0)
    at = start
    for m in range(1, len(cells)):
        if cells[m] != cells[m - 1]:
            at = start + d.span(CELL * m - 8, CELL * m, CELL * m + 8)
            yield from d.until(at - OUT)
            if cells[m]:
                d.release(LINE)
            else:
                d.drive(LINE, 0)
    return at


def listen(d, rise):
    """Wait for the hub's answer to our message that ended at ``rise``.

    Returns (kind, bytes, last rising edge); kind is "silent", "damaged" or "ok".
    """
    seen = yield from d.edge(LINE, "fall", rise + SILENT + LAG - d.t)
    if seen is None:
        return "silent", None, None
    first = len(START)
    tail = first + 12 * HUB_BYTES
    cells = []
    for m in range(first, tail + 1):        # look at the middle of each cell; seen already contains the lag
        yield from d.until(seen + CELL * m + CELL // 2)
        cells.append(d.level(LINE))
    end = yield from d.wait(LINE, 1, 2 * CELL)
    if cells[-1] or end is None:            # no proper tail: the sheet rules this out, so use the nominal end
        end = seen + CELL * (tail + 1)
        yield from d.until(end)
    data = from_cells(cells[:-1])
    return ("damaged" if data is None else "ok"), data, end - LAG


def setup(d):
    d.release(LINE)


def transact(d, txn, k):
    tag, load = txn["tag"], txn["load"]
    reply = {"result": None, "again": 0, "power": None, "price": None, "meter": None, "reason": None, "retry": None}

    def over(result):
        reply["result"] = result
        return reply

    def head(kind):
        return kind << 4 | tag

    stage, ticket = 1, None
    # ASK starts as soon as possible after the call, without any waiting time (section 3)
    rise = yield from send(d, d.t + OUT, [head(ASK), load, txn["want"], txn["hold"]])
    while True:
        kind, data, end = yield from listen(d, rise)
        if kind == "silent":
            return over("silent")
        if kind == "damaged":
            if reply["again"]:
                return over("damaged")
            reply["again"] = 1
            rise = yield from send(d, end + d.span(*REACTION), [head(AGAIN), stage])
            continue

        first, a, b, c = data
        what = first >> 4
        if first & 15 != tag or what not in ((OFFER, DENY) if stage == 1 else (SEAL,)):
            return over("foreign")
        if what == SEAL:
            if a != ticket:
                return over("foreign")
            reply["meter"] = b | c << 8
            return over("sealed")
        if what == DENY:
            reply["reason"], reply["retry"] = a, b | c << 8
            return over("denied")

        reply["power"], reply["price"], ticket = a, b, c
        cause = (1 if a < txn["floor"] else 0) | (2 if b > txn["limit"] else 0)
        if cause:
            rise = yield from send(d, end + d.span(*REACTION), [head(DROP), cause])
            yield from d.until(rise + LAG)  # over on the wire, and seen to be so
            return over("dropped")
        rise = yield from send(d, end + d.span(*REACTION), [head(TAKE), (ticket + load) & 255])
        stage = 2
