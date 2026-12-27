"""Hearthline heater tile (the device), built from sheet.md alone. Interface: see softbench.py.

Time bookkeeping: the device sees an edge LAG ticks after it happened, and what it drives at tick x is on the wire
at tick x + 1. "Real" ticks below are ticks on the wire.
"""

LAG = 3             # an edge seen at d.t happened at d.t - LAG
OUT = 1             # a drive() at d.t is on the wire at d.t + OUT
QUIET = 300         # section 6: LINE low this long after the last edge ends a silent exchange

READ, SET, NUDGE, SURVEY = 0, 1, 2, 3
DONE, LIMITED, REFUSED = 0, 1, 2
BROADCAST = 63
REQUEST_START = (1, 0)      # p1 p0 for B0, section 5
REPLY_START = (0, 1)


# ---- message layout and check rule (sections 4 and 5) ----

def parity(x):
    return bin(x).count("1") & 1


def rotl8(x, n):
    n %= 8
    return ((x << n) | (x >> (8 - n))) & 0xFF


def encode(data, start):
    """All cells (a, b) of a message with these data bytes: bytes, seam, guard pairs and knot."""
    seam = 0
    for i, x in enumerate(data):
        seam ^= rotl8(x, i)
    p1, p0 = start
    cells, guard_ones = [], 0
    for x in list(data) + [seam]:
        for shift in (6, 4, 2, 0):
            cells.append(((x >> (shift + 1)) & 1, (x >> shift) & 1))
        p1, p0 = parity(x & 0xDB) ^ p0, parity(x & 0x6D) ^ p1
        cells.append((p1, p0))
        guard_ones += p1 + p0
    k1 = guard_ones & 1
    n_cells = len(cells) + 1
    ones = sum(a + b for a, b in cells) + k1
    wanted = 1 if n_cells % 2 == 0 else 0       # odd number of ones if N is even, even if N is odd
    cells.append((k1, (ones & 1) ^ wanted))
    return cells


def data_bytes(cells):
    """The n data bytes of a message of N = 5(n+1) + 1 cells, unchecked."""
    n = (len(cells) - 1) // 5 - 1
    data = []
    for i in range(n):
        x = 0
        for a, b in cells[5 * i:5 * i + 4]:
            x = (x << 2) | (a << 1) | b
        data.append(x)
    return data


# ---- receiving ----

def drop_ready(d, first):
    """READY falls at most 400 ticks after the first edge of the request (real tick ``first``)."""
    yield from d.until(first + d.span(6, 60, 400) - OUT)
    d.drive("READY", 0)


def receive(d):
    """Take in one request. Returns (cells or None, tick at which its last edge so far was seen)."""
    yield from d.edge("LINE", "rise")
    d.spawn(drop_ready(d, d.t - LAG))
    last = d.t
    for _ in range(2):                          # end of the flare's high part, then the first opening edge
        if (yield from d.change("LINE", 600)) is None:
            return None, last
        last = d.t

    cells, n_cells = [], None
    while True:
        opening, a, b = d.t, 0, 0
        while True:
            if (yield from d.change("LINE", QUIET)) is None:
                return None, last               # broken off
            last = d.t
            after = last - opening
            if 30 <= after < 90 and not a:
                a = 1
            elif 90 <= after < 150 and not b:
                b = 1
            elif 150 <= after < 210:
                break                           # next opening edge, or the closing edge
            else:
                return None, last               # no edge belongs here
        cells.append((a, b))
        if n_cells is None:                     # the first cell is the type
            n_cells = 26 if (a << 1) | b in (SET, SURVEY) else 21
        if len(cells) == n_cells:
            if d.level("LINE") != 0:
                return None, last               # rising closing edge
            return cells, last


def settle(d, last):
    """Wait until LINE has been low for QUIET ticks after its last edge."""
    while True:
        left = last + QUIET - d.t
        if left <= 0 and d.level("LINE") == 0:
            return
        if (yield from d.change("LINE", left if left > 0 else None)) is not None:
            last = d.t


# ---- replying (sections 3 and 7) ----

def send(d, cells, e):
    """Send the reply. ``e`` is the real tick of the closing edge E of the request."""
    rise = d.span(160, 300, 480)
    start = d.span(120, 140, rise)
    t = e + rise - OUT                          # from here on t counts ticks of drive()
    if start < rise:
        yield from d.until(e + start - OUT)
        d.drive("LINE", 0)
    yield from d.until(t)
    level = 1
    d.drive("LINE", level)

    t += d.span(232, 240, 248)
    yield from d.until(t)
    level = 0
    d.drive("LINE", level)

    t += d.span(112, 120, 128)
    for a, b in cells:
        yield from d.until(t)                   # opening edge
        level ^= 1
        d.drive("LINE", level)
        if a:
            yield from d.until(t + d.span(52, 60, 68))
            level ^= 1
            d.drive("LINE", level)
        if b:
            yield from d.until(t + d.span(112, 120, 128))
            level ^= 1
            d.drive("LINE", level)
        t += d.span(172, 180, 188)
    yield from d.until(t)                       # closing edge C; the check rule makes it a falling one
    d.drive("LINE", 0)

    yield from d.until(t + d.span(20, 50, 100))
    d.release("LINE")
    yield from d.sleep(2)                       # let the release reach the wire before the exchange ends


# ---- the exchange (sections 6 and 8) ----

def carry_out(kind, arg, readings, setpoint, ceiling):
    """Returns (outcome, value, setpoint afterwards, mask or None)."""
    if kind == READ:
        return DONE, readings[arg & 3], setpoint, None      # channels above 3 are not defined on the sheet
    if kind == SET:
        if arg <= ceiling:
            return DONE, arg, arg, None
        return REFUSED, ceiling, setpoint, None
    if kind == NUDGE:
        new = setpoint + arg
        if new < 0:
            return LIMITED, 0, 0, None
        if new > ceiling:
            return LIMITED, ceiling, ceiling, None
        return DONE, new, new, None
    mask = sum(1 << i for i, r in enumerate(readings) if r >= arg)
    return DONE, max(readings), setpoint, mask


def result(event, setpoint, kind=None, ticket=None, argument=None):
    return {"event": event, "type": kind, "ticket": ticket, "argument": argument, "setpoint": setpoint}


def setup(d):
    d.drive("READY", 0)


def transact(d, txn, k):
    own, setpoint, ceiling = txn["address"], txn["setpoint"], txn["ceiling"]
    readings = list(txn["readings"])
    d.drive("READY", 1)

    cells, last = yield from receive(d)
    data = data_bytes(cells) if cells else None
    if data is None or encode(data, REQUEST_START) != cells:
        yield from settle(d, last)
        return result("damaged", setpoint)

    kind, address, ticket = data[0] >> 6, data[0] & 0x3F, data[1]
    if address not in (own, BROADCAST):
        yield from settle(d, last)
        return result("foreign", setpoint)

    arg = data[2]
    if kind in (SET, SURVEY):
        arg = (data[2] << 8) | data[3]
    elif kind == NUDGE and arg >= 128:
        arg -= 256
    outcome, value, setpoint, mask = carry_out(kind, arg, readings, setpoint, ceiling)

    if address == BROADCAST:
        yield from settle(d, last)
        return result("broadcast", setpoint, kind, ticket, arg)

    reply = [(outcome << 6) | own, ticket]
    if mask is not None:
        reply.append(mask)
    reply += [value >> 8, value & 0xFF]
    yield from send(d, encode(reply, REPLY_START), last - LAG)
    return result("answered", setpoint, kind, ticket, arg)
