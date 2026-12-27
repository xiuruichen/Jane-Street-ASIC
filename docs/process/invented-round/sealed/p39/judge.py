"""Test of a Maypole hub. The peer is the rotor head, which only sends."""
from wires import Fail

LINES = ("A", "B", "C", "D", "E")
WIRES = {"A": "in", "B": "in", "C": "in", "D": "in", "E": "in", "READY": "out"}
IDLE = {"A": 1, "B": 1, "C": 0, "D": 0, "E": 0}
READY = "READY"
MAX_TICKS = 900_000
TAIL = 3000

STATES = ("AB", "CD", "AE", "BC", "DE", "AC", "BD", "CE", "AD", "BE")
MARK = 8                    # as a symbol: step size - 1
GRACE = 2
READY_LOW = 300
READY_WAIT = 50_000
PULSE, STRAIN, SPIN, LABEL = range(4)
KEYS = ("kind", "station", "serial", "data", "flaws")

# (kind, data rows or None for random, what is disturbed, meant for the listener)
CASES_ALL = [(STRAIN, 7, None, True), (SPIN, 3, "guard", True), (PULSE, 0, "guard", True)]
CASES_ONE = [(PULSE, 0, None, True), (STRAIN, None, "data", True), (SPIN, 3, None, True),
             (LABEL, None, None, True), (LABEL, None, "foot", True),
             (LABEL, 7, "last guard", True),
             (STRAIN, None, None, False), (LABEL, None, "data", False)]


def transactions(rng):
    stations = rng.sample(range(15), len(CASES_ONE)) + [15] * len(CASES_ALL)
    rng.shuffle(stations)
    return [{"station": s} for s in stations]


# ---- coding ----
def rot(x):
    return ((x << 1) & 7) | (x >> 2)


def split(word):
    return [(word >> 9) & 7, (word >> 6) & 7, (word >> 3) & 7, word & 7]


def join(d):
    return d[0] * 512 + d[1] * 64 + d[2] * 8 + d[3]


def guard(d, r):
    return d[0] ^ rot(d[1]) ^ rot(rot(d[2])) ^ d[3] ^ r


def foot(rows):
    f = [0, 0]
    for d in rows:
        f[0] ^= d[0] ^ d[1]
        f[1] ^= d[2] ^ d[3]
    return f


def build(rng, case, listen, serial):
    """Digits of one message as they arrive, and what the hub has to return."""
    kind, n, hit, mine = case
    if mine:
        station = rng.randrange(15) if listen == 15 else listen
    else:
        station = rng.choice([s for s in range(15) if s != listen])
    if n is None:
        n = rng.randint(1, 7)
    words = [rng.randrange(4096) for _ in range(n)]
    if kind == STRAIN:
        words[0] |= 2048                                    # at least one negative reading
    if kind == SPIN and words[0] == words[1]:
        words[1] ^= 1
    rows = [split(w) for w in [kind << 9 | station << 5 | serial] + words]
    guards = [guard(d, r) for r, d in enumerate(rows)]
    feet = foot(rows)
    if hit == "data":
        for pos in rng.sample(range(4 * n), 2):
            rows[1 + pos // 4][pos % 4] ^= rng.randint(1, 7)
    elif hit == "guard":
        guards[rng.randrange(n + 1)] ^= rng.randint(1, 7)
    elif hit == "last guard":
        guards[n] ^= rng.randint(1, 7)
    elif hit == "foot":
        feet[rng.randrange(2)] ^= rng.randint(1, 7)

    symbols = [MARK]
    for d, g in zip(rows, guards):
        symbols += d + [g]
    symbols += [MARK] + feet

    if not mine:
        return symbols, None
    got = [join(d) for d in rows[1:]]
    if kind == PULSE:
        data = None
    elif kind == STRAIN:
        data = [v - 4096 if v & 2048 else v for v in got]
    elif kind == SPIN:
        data = [got[0] * 4096 + got[1], got[2]]
    else:
        data = "".join(chr(32 + (v >> 6)) + chr(32 + (v & 63)) for v in got)
    flaws = sum(1 << r for r, d in enumerate(rows) if guard(d, r) != guards[r])
    want = foot(rows)
    flaws |= 256 * (want[0] != feet[0]) | 512 * (want[1] != feet[1])
    return symbols, {"kind": kind, "station": station, "serial": serial, "data": data, "flaws": flaws}


# ---- the other side of the wires ----
def rotor(w, txns):
    state = 0
    for k, want in enumerate(w.log["symbols"]):
        yield from w.begun(k)
        yield from w.sleep(w.span(200, 600, 2000) - 1)      # the edge is on the wire one tick after drive()
        if w.level(READY) != 1:
            w.fail("exchange %d: READY went low before the message began" % k)
        base = w.t
        w.log["start"].append(base + 1)                     # tick at which the first edge is on the wire
        for i, symbol in enumerate(want):
            if i:
                base += w.span(64, 80, 120)
            new = (state + symbol + 1) % 10
            moving = [n for n in LINES if (n in STATES[state]) != (n in STATES[new])]
            w.rng.shuffle(moving)
            late = [0] + sorted(w.span(0, 4, 8) for _ in moving[1:])
            for name, off in zip(moving, late):
                yield from w.until(base + off)
                w.drive(name, int(name in STATES[new]))
            state = new
        if w.done >= k:
            w.fail("exchange %d: transact returned before the last step of the message" % k)
        w.log["end"].append(w.t + 1)


def rises(w):
    """Notes for which exchange transact had been called when READY rose."""
    while True:
        yield from w.change(READY)
        if w.level(READY):
            w.log["rises"][w.t] = w.txn


def patience(w, n):
    for k in range(n):
        while w.txn < k:
            yield ("c", ("*",), None)
        if (yield from w.wait(READY, 1, READY_WAIT + GRACE)) is None:
            w.fail("exchange %d: READY did not go high within %d ticks after transact was called" % (k, READY_WAIT))


def peers(w, txns):
    rng = w.rng
    for_all, for_one = list(CASES_ALL), list(CASES_ONE)
    rng.shuffle(for_all)
    rng.shuffle(for_one)
    serial = rng.randrange(32)
    w.log.update(symbols=[], want=[], start=[], end=[], rises={})
    for k, txn in enumerate(txns):
        case = (for_all if txn["station"] == 15 else for_one).pop()
        symbols, want = build(rng, case, txn["station"], (serial + k) % 32)
        w.log["symbols"].append(symbols)
        w.log["want"].append(want)
    return [rises(w), patience(w, len(txns)), rotor(w, txns)]


# ---- the verdict ----
def check_ready(w, n):
    start, end = w.log["start"], w.log["end"]
    if w.trace[READY][0][1]:
        raise Fail("READY is high before transact was called for exchange 0")
    first = w.edges(READY, 0, start[0] if start else 1 << 60)
    if len(first) > 1:
        raise Fail("exchange 0: READY changed more than once before the message")
    for t, _ in first:
        if w.log["rises"].get(t, 0) < 0:
            raise Fail("exchange 0: READY went high before transact was called")
    for k in range(n):
        if k >= len(start):
            if w.level(READY):
                raise Fail("exchange %d: transact returned before the message began" % k)
            raise Fail("exchange %d: READY did not go high, so the message could not be sent" % k)
        if k >= len(end):
            raise Fail("exchange %d: transact returned before the last step of the message" % k)
        found = w.edges(READY, start[k], start[k + 1] if k + 1 < len(start) else 1 << 60)
        if not found or found[0][0] > start[k] + READY_LOW + GRACE:
            raise Fail("exchange %d: READY did not go low within %d ticks after the first edge of the message"
                       % (k, READY_LOW))
        for t, level in found[1:]:
            if level and w.log["rises"].get(t, k + 1) <= k:
                raise Fail("exchange %d: READY went high again before transact was called for the next exchange" % k)
        if len(found) > (2 if k + 1 < n else 1):
            raise Fail("exchange %d: READY has extra edges after it went low" % k)


def check(w, txns, replies):
    check_ready(w, len(txns))
    if len(replies) != len(txns):
        raise Fail("%d exchanges were asked for, but %d were returned" % (len(txns), len(replies)))
    for k, (want, got) in enumerate(zip(w.log["want"], replies)):
        if want is None:
            if got is not None:
                raise Fail("exchange %d: the message was from another station, so transact must return None, not %r"
                           % (k, got))
            continue
        if got is None:
            raise Fail("exchange %d: transact returned None, but the message was from a station it listens to" % k)
        if not isinstance(got, dict) or set(got) != set(KEYS):
            raise Fail("exchange %d: transact must return a dict with the keys %s, not %r" % (k, ", ".join(KEYS), got))
        for key in KEYS:
            if type(got[key]) is not type(want[key]) or got[key] != want[key]:
                raise Fail("exchange %d: wrong value of '%s': %r was returned, %r is right"
                           % (k, key, got[key], want[key]))
