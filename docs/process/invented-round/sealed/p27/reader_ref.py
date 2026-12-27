"""MOORLINE device, built from sheet.md alone. Interface: see softbench.py.

All times are absolute ticks of our own drives. A drive shows on the wire one tick later, always, so every
interval on the wire equals the interval between the drives.
"""

LANES = ("LEFT", "RIGHT")
DIVIDER = (2, 2)
LOAD, ALARM, LABEL, TRACE, ALIVE = 1, 2, 3, 4, 5

START_DELAY = 10        # ticks from the call of transact to WAKE at the earliest (the sheet allows 0 to 150,000)
REST = 400              # minimum; the sheet gives no maximum


def octal(value, count):
    """``value`` as ``count`` base-8 figures, most significant first."""
    return [(value >> (3 * i)) & 7 for i in reversed(range(count))]


def body_of(txn):
    kind = txn["kind"]
    if kind == ALIVE:
        return []
    out = [txn["line"]]
    if kind == LOAD:
        out += octal(txn["tension"], 5) + octal(txn["trend"] + 256, 3)
    elif kind == ALARM:
        out += [txn["cause"]] + octal(txn["peak"], 5)
    elif kind == LABEL:
        out.append(len(txn["text"]) - 1)
        for c in txn["text"]:
            out += octal(ord(c) - 32, 2)
    elif kind == TRACE:
        out.append(len(txn["readings"]) - 1)
        for r in txn["readings"]:
            out += octal(r, 4)
    else:
        raise ValueError(f"unknown kind {kind}")
    return out


def check_of(figures):
    total = sum((f + 1) * (7 + 11 * i) for i, f in enumerate(figures))      # i counts from 0 here
    return 4092 - total % 4093


def frame_of(txn, copy, tally):
    """(steps from the first of the header to the last of the check, check)"""
    header = [txn["kind"], copy, tally] + octal(txn["station"], 2)
    body = body_of(txn)
    check = check_of(header + body)
    steps = []
    for section in (header, body, octal(check, 4)):
        if steps:
            steps += DIVIDER
        for f in section:
            steps += divmod(f, 3)
    return steps, check


def setup(d):
    for name in ("WAKE",) + LANES:
        d.drive(name, 0)
    d.mem.update(tally=0, fell=None, lanes={"LEFT": 0, "RIGHT": 0})


def flip(d, name):
    lanes = d.mem["lanes"]
    lanes[name] ^= 1
    d.drive(name, lanes[name])


def flip_all(d, names):
    """Change one lane, or both with a skew and in either order. Begins now."""
    names = list(names)
    if len(names) == 2:
        if d.rng.random() < 0.5:
            names.reverse()
        second = d.t + d.span(0, 0, 6)
        flip(d, names[0])
        yield from d.until(second)
        flip(d, names[1])
    elif names:
        flip(d, names[0])


def send_frame(d, steps, start):
    """Send one frame whose start mark begins at tick ``start``. Returns the time of the last step of the check."""
    yield from d.until(start)
    flip(d, "LEFT")
    t = start + d.span(84, 96, 108)
    yield from d.until(t)
    flip(d, "RIGHT")
    t += d.span(132, 144, 156)
    for n, step in enumerate(steps):
        if n:
            t += d.span(40, 48, 56)
        yield from d.until(t)
        yield from flip_all(d, (LANES[:1], LANES[1:], LANES)[step])
    high = [name for name in LANES if d.mem["lanes"][name]]
    if high:
        yield from d.until(t + d.span(128, 144, 160))
        yield from flip_all(d, high)
    return t


def transact(d, txn, k):
    tally = d.mem["tally"]
    d.mem["tally"] = (tally + 1) % 8
    frames = [frame_of(txn, copy, tally) for copy in range(2 if txn["kind"] == ALARM else 1)]

    rise = d.t + START_DELAY
    if d.mem["fell"] is not None:
        rise = max(rise, d.mem["fell"] + REST)
    yield from d.until(rise)
    d.drive("WAKE", 1)

    last = None
    for steps, _ in frames:
        start = rise + d.span(240, 300, 360) if last is None else last + d.span(640, 720, 800)
        last = yield from send_frame(d, steps, start)

    yield from d.until(last + d.span(216, 240, 264))
    d.drive("WAKE", 0)
    d.mem["fell"] = d.t
    yield from d.wait("WAKE", 0)        # return only once the fall is on the wire
    return {"tally": tally, "checks": [check for _, check in frames]}
