"""Test of a HAGGLE device. This file plays the hub."""

WIRES = {"LINE": "od"}
IDLE = {}
READY = None
MAX_TICKS = 1_200_000
TAIL = 6000

LINE = "LINE"
CELL, TOL, GRACE = 60, 8, 2
REACT_MIN, REACT_MAX = 40, 150
GIVE_UP = 200_000           # the hub's patience for one ASK; the whole run is bounded by MAX_TICKS, as the sheet says
MARK = [0, 0, 0, 0, 1, 1]
CODE = {0: (0, 1, 1), 1: (0, 0, 1), 2: (1, 0, 1), 3: (1, 1, 0)}
PAIR = {v: k for k, v in CODE.items()}
INVALID = [(0, 0, 0), (0, 1, 0), (1, 0, 0), (1, 1, 1)]
ASK, TAKE, DROP, AGAIN, OFFER, DENY, SEAL = 0x1, 0x2, 0x4, 0x7, 0x8, 0xB, 0xD
KEYS = ("result", "again", "power", "price", "meter", "reason", "retry")

# (what the hub says to ASK, how often damaged, what it says to TAKE, how often damaged)
CASES = [
    ("fair", 0, "seal", 0),
    ("edge", 0, "silent", 0),
    ("low", 0, None, 0),
    ("dear", 0, None, 0),
    ("both", 1, None, 0),
    ("deny", 0, None, 0),
    ("silent", 0, None, 0),
    ("fair", 2, None, 0),
    ("foreign", 0, None, 0),
    ("fair", 0, "seal", 1),
    ("fair", 1, "seal", 1),
    ("fair", 0, "foreign", 0),
]
DAMAGE = ["bit", "bit", "check", "two", "triplet", "triplet"]      # one for each damaged message of a run


def transactions(rng):
    tags = list(range(16))
    rng.shuffle(tags)
    out = []
    for k in range(len(CASES)):
        want = rng.randint(20, 255)
        out.append({"tag": tags[k], "load": rng.randint(1, 255), "want": want, "hold": rng.randint(0, 255),
                    "floor": rng.randint(1, want), "limit": rng.randint(0, 254)})
    return out


# ---- coding ----
def check_bytes(body):
    nib = []
    for b in body:
        nib += [b >> 4, b & 15]
    nib += [0] * (8 - len(nib))
    r_bits = u = d = 0
    for r, n in enumerate(nib):
        if bin(n).count("1") % 2 == 0:
            r_bits |= 1 << r
        for j in range(4):
            u ^= ((n >> ((j + r) % 4)) & 1) << j
            d ^= ((n >> ((j - r) % 4)) & 1) << j
    return [r_bits, u << 4 | (d ^ 15)]


def to_triplets(data):
    return [CODE[(b >> s) & 3] for b in data for s in (6, 4, 2, 0)]


def damaged_triplets(rng, body, kind):
    data = body + check_bytes(body)
    if kind == "triplet":
        trip = to_triplets(data)
        trip[rng.randrange(len(trip))] = rng.choice(INVALID)
        return trip
    if kind == "bit":
        bits = [rng.randrange(8 * len(body))]
    elif kind == "check":
        bits = [rng.randrange(8 * len(body), 8 * len(data))]
    else:
        bits = rng.sample(range(8 * len(data)), 2)
    for b in bits:
        data[b // 8] ^= 1 << (b % 8)
    assert check_bytes(data[:-2]) != data[-2:]
    return to_triplets(data)


def hexes(data):
    return " ".join("%02X" % b for b in data)


# ---- the hub on the wire ----
def hear(w, k, name, t0, body):
    """Receive the device's message that began at t0 and compare it. Returns the tick of its last rising edge."""
    who = "exchange %d: %s" % (k, name)
    want = body + check_bytes(body)
    n = len(MARK) + 12 * len(want) + 1
    yield from w.until(t0 + CELL * n + TOL + GRACE + 1)
    edges = w.edges(LINE, t0, w.t + 1)
    used = set()
    for t, _ in edges:
        m = (t - t0 + CELL // 2) // CELL
        if abs(t - t0 - m * CELL) > TOL + GRACE:
            w.fail("%s has an edge %d ticks after its first edge, more than 8 ticks away from a multiple of 60"
                   % (who, t - t0))
        if m in used:
            w.fail("%s has more than one edge at cell boundary %d" % (who, m))
        used.add(m)
    cells, level, i = [], 0, 0
    for c in range(n):
        while i < len(edges) and edges[i][0] <= t0 + CELL * c + CELL // 2:
            level = edges[i][1]
            i += 1
        cells.append(level)
    if cells[:6] != MARK:
        w.fail("%s has the start mark %s instead of 000011" % (who, "".join(map(str, cells[:6]))))
    got = []
    for b in range(len(want)):
        v = 0
        for q in range(4):
            at = 6 + 12 * b + 3 * q
            trip = tuple(cells[at:at + 3])
            if trip not in PAIR:
                w.fail("%s has the invalid triplet %d%d%d in byte %d" % ((who,) + trip + (b,)))
            v = v << 2 | PAIR[trip]
        got.append(v)
    if got[:-2] != body:
        w.fail("%s should be the bytes %s before the check, but %s was sent" % (who, hexes(body), hexes(got[:-2])))
    if got[-2:] != want[-2:]:
        w.fail("%s has a wrong check field: %s instead of %s" % (who, hexes(got[-2:]), hexes(want[-2:])))
    if cells[-1] != 0:
        w.fail("%s has no low tail cell" % who)
    if w.level(LINE) != 1:
        w.fail("%s: LINE was not let go after the tail" % who)
    rise = edges[-1][0]
    w.log["spans"].append((t0, rise))
    return rise


def speak(w, k, triplets, rise):
    """Send a message of the hub after the device's message that ended at ``rise``. Returns its last rising edge."""
    t0 = rise + w.span(120, 300, 600)
    cells = MARK + [c for t in triplets for c in t] + [0, 1]
    before = 1
    for m, level in enumerate(cells):
        if level != before:
            yield from w.until(t0 + CELL * m + (w.span(-TOL, 0, TOL) if m else 0) - 1)
            if level:
                w.release(LINE)
            else:
                w.drive(LINE, 0)
            before = level
    yield from w.sleep(1)
    if any(v == 0 and t > rise for t, v in w.drives[LINE]):
        w.fail("exchange %d: the device pulled LINE low while it had to listen to the hub" % k)
    return w.t


def reaction(w, k, name, rise, body):
    """Wait for the device's reaction to the hub's message that ended at ``rise``, and receive it."""
    t = yield from w.wait(LINE, 0, 1500)
    if t is None:
        w.fail("exchange %d: no %s came after the hub's message" % (k, name))
    if t - rise > REACT_MAX + GRACE:
        w.fail("exchange %d: %s came too late, %d ticks after the hub's message (at most 150)" % (k, name, t - rise))
    if t - rise < REACT_MIN - GRACE:
        w.fail("exchange %d: %s came too early, %d ticks after the hub's message (at least 40)" % (k, name, t - rise))
    return (yield from hear(w, k, name, t, body))


def say(w, k, txn, body, bad, stage, rise, out, kinds):
    """Send body, the first ``bad`` times damaged. Returns the last rising edge, or None if the damage ends it."""
    while True:
        if not bad:
            return (yield from speak(w, k, to_triplets(body + check_bytes(body)), rise))
        bad -= 1
        rise = yield from speak(w, k, damaged_triplets(w.rng, body, kinds.pop()), rise)
        if out["again"]:
            return None
        out["again"] = 1
        rise = yield from reaction(w, k, "AGAIN", rise, [AGAIN << 4 | txn["tag"], stage])


def quiet(w, k, why):
    """Until the next exchange is asked for, the device must leave LINE alone."""
    while w.txn <= k:
        if w.level(LINE) == 0:
            w.fail(why)
        yield from w.change((LINE, "*"))


def two_bytes(rng):
    lo = rng.randint(0, 255)
    hi = (lo + rng.randint(1, 255)) % 256
    return lo, hi


def exchange(w, k, txn, case, kinds, out):
    """Play one exchange. Fills ``out`` with what the device must return; returns the reason for silence after it."""
    rng = w.rng
    first, bad1, second, bad2 = case
    tag, load, floor, limit = txn["tag"], txn["load"], txn["floor"], txn["limit"]
    t = yield from w.wait(LINE, 0, GIVE_UP)
    if t is None:
        w.fail("exchange %d: no ASK within 200000 ticks" % k)
    w.log["asked"] = k
    rise = yield from hear(w, k, "ASK", t, [ASK << 4 | tag, load, txn["want"], txn["hold"]])
    if first == "silent":
        out["result"] = "silent"
        return "after an ASK that the hub left unanswered nothing may be sent"

    power, price, ticket = rng.randint(floor, txn["want"]), rng.randint(0, limit), rng.randint(0, 255)
    if k == w.log["wrap"]:
        ticket = rng.randint(256 - load, 255)           # the countersign must wrap round
    if first == "edge":
        power, price = floor, limit
    if first == "low":
        power = floor - 1
    if first == "dear":
        price = limit + 1
    if first == "both":
        power, price = rng.randint(0, floor - 1), rng.randint(limit + 1, 255)
    body = [OFFER << 4 | tag, power, price, ticket]
    if first == "deny":
        reason, (lo, hi) = rng.randint(0, 255), two_bytes(rng)
        body = [DENY << 4 | tag, reason, lo, hi]
    if first == "foreign":
        body[0] = rng.choice([OFFER << 4 | (tag + rng.randint(1, 15)) % 16, SEAL << 4 | tag])

    rise = yield from say(w, k, txn, body, bad1, 1, rise, out, kinds)
    if rise is None:
        out["result"] = "damaged"
        return "a damaged message after the one AGAIN must not be answered"
    if first == "foreign":
        out["result"] = "foreign"
        return "a foreign message must not be answered"
    if first == "deny":
        out.update(result="denied", reason=reason, retry=lo | hi << 8)
        return "a DENY must not be answered"
    out.update(power=power, price=price)
    cause = (1 if power < floor else 0) + (2 if price > limit else 0)
    if cause:
        yield from reaction(w, k, "DROP", rise, [DROP << 4 | tag, cause])
        out["result"] = "dropped"
        return "nothing may be sent after a DROP"
    rise = yield from reaction(w, k, "TAKE", rise, [TAKE << 4 | tag, (ticket + load) % 256])
    if second == "silent":
        out["result"] = "silent"
        return "after a TAKE that the hub left unanswered nothing may be sent"

    lo, hi = two_bytes(rng)
    body = [SEAL << 4 | tag, ticket, lo, hi]
    if second == "foreign":
        what = rng.choice(["ticket", "tag", "type"])
        if what == "ticket":
            body[1] = (ticket + rng.randint(1, 255)) % 256
        elif what == "tag":
            body[0] = SEAL << 4 | (tag + rng.randint(1, 15)) % 16
        else:
            body[0] = OFFER << 4 | tag
    rise = yield from say(w, k, txn, body, bad2, 2, rise, out, kinds)
    if rise is None:
        out["result"] = "damaged"
        return "a damaged message after the one AGAIN must not be answered"
    if second == "foreign":
        out["result"] = "foreign"
        return "a foreign message must not be answered"
    out.update(result="sealed", meter=lo | hi << 8)
    return "a SEAL must not be answered"


def hub(w, txns):
    cases, kinds = list(CASES), list(DAMAGE)
    w.rng.shuffle(cases)
    w.rng.shuffle(kinds)
    w.log["wrap"] = cases.index(CASES[0])
    yield from quiet(w, -1, "LINE was pulled low before the first exchange was asked for")
    for k, txn in enumerate(txns):
        yield from w.begun(k)
        out = dict.fromkeys(KEYS)
        out["again"] = 0
        why = yield from exchange(w, k, txn, cases[k], kinds, out)
        w.log["expect"].append(out)
        yield from quiet(w, k, "exchange %d: LINE was pulled low, but %s" % (k, why))


def peers(w, txns):
    w.log.update(spans=[], expect=[], asked=-1)
    return [hub(w, txns)]


def check(w, txns, replies):
    expect = w.log["expect"]
    if len(expect) < len(txns):
        k = len(expect)
        if w.log["asked"] < k:
            w.fail("exchange %d: no ASK was sent" % k)
        w.fail("exchange %d was not completed on the wire before transact returned" % k)
    if len(replies) != len(txns):
        w.fail("%d exchanges were asked for, but transact returned %d times" % (len(txns), len(replies)))
    if w.drives[LINE][0][1] == 0:
        w.fail("LINE was not let go at the end of the setup")
    for t, v in w.drives[LINE]:
        if v == 0 and not any(a <= t <= b for a, b in w.log["spans"]):
            w.fail("at tick %d the device pulled LINE low outside of its own messages" % t)
    for k, (want, got) in enumerate(zip(expect, replies)):
        if not isinstance(got, dict):
            w.fail("exchange %d: transact returned %r instead of a dict" % (k, got))
        if set(got) != set(KEYS):
            w.fail("exchange %d: transact returned the keys %s instead of %s"
                   % (k, sorted(map(str, got)), sorted(KEYS)))
        for key in KEYS:
            if got[key] != want[key] or isinstance(got[key], (bool, float)):
                w.fail("exchange %d: transact returned %s = %r instead of %r" % (k, key, got[key], want[key]))
