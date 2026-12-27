"""CASKET dispensing head (the device), built from sheet.md alone.

Bench facts used here: a level driven at tick T is on the wire at T + 1, and an edge on the wire at tick T is seen at T + 3.
All times kept in variables named *_edge are ticks on the wire, not ticks at which the device saw or did something.
"""
LINE = "LINE"
CELL, TOL = 60, 6
LAG = 3                 # wire -> device
OUT = 1                 # device -> wire
END_OF_MESSAGE = 360
SILENCE = 2000
PAUSE, PAUSE_AFTER_SILENCE = 600, 2000

ASK, OFFER, REFUSE, TAKE, PASS, AGAIN = 0x9, 0x6, 0xA, 0x3, 0xC, 0x5
QUADS = {OFFER: 15, REFUSE: 6}


def nibbles(value, n):
    """Highest nibble first."""
    return [(value >> (4 * i)) & 15 for i in reversed(range(n))]


def number(nibs):
    v = 0
    for x in nibs:
        v = v << 4 | x
    return v


def check_field(nibs):
    reg = 0x6B5
    for nib in nibs:
        for i in range(4):
            x = (reg >> 11) ^ (nib >> i & 1)
            reg = (reg << 1) & 0xFFF
            if x:
                reg ^= 0x9D3
    return reg


def message_cells(nibs):
    """All cells of a device message, from the start mark to the low cell of the closing mark."""
    cells = [0] * 7 + [1]
    for n in nibs + nibbles(check_field(nibs), 3):
        b = [n >> i & 1 for i in range(4)]
        cells += [b[0], b[1], 1 - b[1], b[2], b[3]]
    return cells + [1, 0]


def decode(runs):
    """runs: cells per level, alternating low, high, ..., low. Returns the nibbles without check, or None if damaged."""
    if runs[0] != 8:
        return None
    cells = []
    for i, n in enumerate(runs[1:]):
        cells += [1 - i % 2] * n
    # one high cell of the start mark, the quads, high + low of the closing mark
    if len(cells) < 3 or cells[-2:] != [1, 0]:
        return None
    body = cells[1:-2]
    if len(body) % 5:
        return None
    nibs = []
    for i in range(0, len(body), 5):
        b0, b1, hinge, b2, b3 = body[i:i + 5]
        if hinge == b1:
            return None
        nibs.append(b0 | b1 << 1 | b2 << 2 | b3 << 3)
    if len(nibs) < 4 or QUADS.get(nibs[0]) != len(nibs):
        return None
    if check_field(nibs[:-3]) != number(nibs[-3:]):
        return None
    return nibs[:-3]


def send(d, nibs, first_edge):
    """Sends a message whose first falling edge is on the wire at first_edge. Returns the tick of its last rising edge."""
    cells = message_cells(nibs)
    yield from d.until(first_edge - OUT)
    i = 0
    while i < len(cells):
        n = 1
        while i + n < len(cells) and cells[i + n] == cells[i]:
            n += 1
        if cells[i]:
            d.release(LINE)
        else:
            d.drive(LINE, 0)
        yield from d.sleep(d.span(CELL * n - TOL, CELL * n, CELL * n + TOL))
        i += n
    d.release(LINE)
    return d.t + OUT


def receive(d, sent_edge):
    """Waits for an answer. Returns (runs, last rising edge), or None if there was silence."""
    seen = yield from d.edge(LINE, "fall", sent_edge + SILENCE + LAG - d.t)
    if seen is None:
        return None
    runs = []
    while True:
        rise = yield from d.edge(LINE, "rise")
        runs.append((rise - seen + CELL // 2) // CELL)
        seen = yield from d.edge(LINE, "fall", END_OF_MESSAGE)
        if seen is None:
            return runs, rise - LAG
        runs.append((seen - rise + CELL // 2) // CELL)


def setup(d):
    d.release(LINE)


def transact(d, txn, k):
    tag, want, least = txn["tag"], txn["want"], txn["least"]
    out = {"result": None, "amount": None, "stock": None, "token": None, "reason": None, "again": 0}

    def finish(result, last_edge, **values):
        pause = PAUSE_AFTER_SILENCE if result == "silent" else PAUSE
        d.mem["next_ask"] = last_edge + pause
        out.update(values, result=result)
        return out

    start = max(d.t + OUT, d.mem.get("next_ask", 0))
    ask = [ASK, tag] + nibbles(txn["item"], 2) + nibbles(want, 3) + nibbles(least, 3)
    last = yield from send(d, ask, start)

    while True:
        got = yield from receive(d, last)
        if got is None:
            return finish("silent", last)
        runs, last = got
        msg = decode(runs)
        if msg is not None:
            break
        if out["again"] == 2:
            return finish("damaged", last)
        out["again"] += 1
        last = yield from send(d, [AGAIN, tag, out["again"]], last + d.span(400, 500, 600))

    if msg[1] != tag:
        return finish("stale", last)
    if msg[0] == REFUSE:
        return finish("refused", last, reason=msg[2])

    grant, stock, token = number(msg[2:5]), number(msg[5:8]), number(msg[8:12])
    if grant >= least:
        result, amount = "taken", min(want, grant)
        reply = [TAKE, tag] + nibbles(amount, 3) + nibbles((token + amount) % 65536, 4)
    else:
        result, amount = "passed", 0
        reply = [PASS, tag] + nibbles(least - grant, 3)
    last = yield from send(d, reply, last + d.span(400, 500, 600))
    # the exchange is over on the wire when this message is, i.e. after 360 ticks of high
    yield from d.until(last + END_OF_MESSAGE)
    return finish(result, last, amount=amount, stock=stock, token=token)
