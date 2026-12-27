"""Test of a PLAIT device (see sheet.md). The peer plays the load pin."""
from wires import Fail  # noqa: F401  (raised through World.fail)

WIRES = {"CK": "in", "SA": "in", "SB": "in", "RDY": "out"}
IDLE = {"CK": 0, "SA": 0, "SB": 0}
READY = "RDY"
MAX_TICKS = 1_010_000                           # the sheet's 1,000,000, the user's last pause and the tail
TAIL = 3000

GRACE = 2
RELEASE_MAX = 300
QUIET_MIN = 400

RING = ((0, 0), (1, 0), (1, 1), (0, 1))         # position -> (SA, SB)
ALIVE, LOAD, LIMIT, NOTE = 0, 1, 2, 3
COUNTS = {ALIVE: (0,), LOAD: (3,), LIMIT: (4,), NOTE: tuple(range(1, 9))}
GOOD = ("alive", "load-", "load+", "limit", "note", "unknown")
DAMAGED = ("flip", "opening", "closing", "extra")               # in every run, and one of these:
ONE_OF = ("over", "misfit", "count", "cut", "knot")
WORDS = {
    "alive": "alive frame", "load-": "load frame, negative load", "load+": "load frame, load not negative",
    "limit": "limit frame", "note": "note frame", "unknown": "frame of an undefined kind",
    "other": "frame for another station",
    "flip": "frame whose check does not match", "opening": "frame that does not open with a knot",
    "closing": "frame of the right length that does not close with a knot",
    "extra": "frame with more symbols after its closing knot",
    "over": "frame with a 6-digit group above 255", "misfit": "frame whose count does not fit its kind",
    "count": "frame whose length does not fit its count", "cut": "frame that stops early",
    "knot": "frame with a knot in the middle",
}
EXCHANGES = len(GOOD) + 1 + len(DAMAGED) + 1    # 12


def transactions(rng):
    return [{"station": s} for s in rng.sample(range(1, 27), EXCHANGES)]


# ---- frames ----
def digits(value, n):
    out = []
    for _ in range(n):
        out.append(value % 3)
        value //= 3
    return out[::-1]


def number(ds):
    v = 0
    for x in ds:
        v = 3 * v + x
    return v


def check_bytes(ds):
    u, v = 90, 195
    for t in ds:
        u = (u + (29, 101, 197)[t]) % 256
        v = (((v << 3) | (v >> 5)) & 255) ^ u
        u, v = v, u
    return u, v


def frame(kind, to, serial, body, count=None):
    """Positions at the rising edges of a frame. Body values above 255 and a false count make bad frames."""
    ds = digits(kind, 2) + digits(len(body) if count is None else count, 2) + digits(to, 3) + digits(serial, 3)
    for b in body:
        ds += digits(b, 6)
    u, v = check_bytes(ds)
    ds += digits(u, 6) + digits(v, 6)
    pos = [0]
    for x in ds:
        pos.append((pos[-1] + x + 1) % 4)
    return pos + [pos[-1]]


def decode(pos, station):
    """(why the frame is damaged or None, value that the device must return)"""
    bad = {"result": "damaged", "symbols": len(pos)}
    steps = [(b - a) % 4 for a, b in zip([0] + pos[:-1], pos)]
    if len(steps) < 24 or steps[0] or steps[-1] or 0 in steps[1:-1]:
        return "knots", bad
    ds = [s - 1 for s in steps[1:-1]]
    kind, n, to, serial = number(ds[0:2]), number(ds[2:4]), number(ds[4:7]), number(ds[7:10])
    if len(steps) != 24 + 6 * n:
        return "length", bad
    groups = [number(ds[i:i + 6]) for i in range(10, len(ds), 6)]
    if max(groups) > 255:
        return "range", bad
    if tuple(groups[-2:]) != check_bytes(ds[:-12]):
        return "check", bad
    if kind in COUNTS and n not in COUNTS[kind]:
        return "misfit", bad
    if to not in (0, station):
        return None, None
    b = groups[:-2]
    out = {"result": "unknown", "to": to, "serial": serial}
    if kind == ALIVE:
        out["result"] = "alive"
    elif kind == LOAD:
        x = b[0] + 256 * b[1]
        out.update(result="load", load=x - 65536 if x > 32767 else x, sway=b[2])
    elif kind == LIMIT:
        out.update(result="limit", low=b[0] + 256 * b[1], high=b[2] + 256 * b[3])
    elif kind == NOTE:
        out.update(result="note", text="".join(map(chr, b)))
    else:
        out["kind"] = kind
    return None, out


def two_bytes(rng, top_min=0, top_max=255):
    """Low byte, high byte; never equal, so that a wrong byte order always shows."""
    hi = rng.randint(top_min, top_max)
    lo = rng.choice([x for x in range(256) if x != hi])
    return [lo, hi]


def load_body(rng):
    return two_bytes(rng) + [rng.randint(0, 255)]


def note_body(rng):
    return [rng.randint(32, 126) for _ in range(rng.randint(1, 8))]


def make(case, rng, to, station, serial):
    if case == "other":                                 # any kind
        case = rng.choice(GOOD)
    if case == "alive":
        return frame(ALIVE, to, serial, [])
    if case == "load-":
        return frame(LOAD, to, serial, two_bytes(rng, 128, 255) + [rng.randint(0, 255)])
    if case == "load+":
        return frame(LOAD, to, serial, two_bytes(rng, 0, 127) + [rng.randint(0, 255)])
    if case == "limit":
        return frame(LIMIT, to, serial, two_bytes(rng) + two_bytes(rng))
    if case == "note":
        return frame(NOTE, to, serial, note_body(rng))
    if case == "unknown":
        body = [rng.randint(0, 255) for _ in range(rng.randint(0, 8))]
        return frame(rng.randint(4, 8), to, serial, body)
    if case == "over":
        body = load_body(rng)
        body[rng.randrange(3)] = rng.randint(256, 728)
        return frame(LOAD, to, serial, body)
    if case == "misfit":
        kind, n = rng.choice([(ALIVE, 1), (LOAD, 2), (LOAD, 4), (LIMIT, 3), (LIMIT, 5), (NOTE, 0)])
        return frame(kind, to, serial, [rng.randint(33, 126) for _ in range(n)])
    if case == "count":                                 # everything is right but the count
        body = note_body(rng)
        return frame(NOTE, to, serial, body, rng.choice([n for n in range(1, 9) if n != len(body)]))
    # the others start from a good frame
    good = frame(LOAD, to, serial, load_body(rng)) if rng.random() < 0.5 else \
        frame(NOTE, to, serial, note_body(rng))
    if case == "closing":                               # a digit in place of the closing knot
        return good[:-1] + [(good[-1] + rng.randint(1, 3)) % 4]
    if case == "extra":                                 # the closing knot is there several times
        return good + [good[-1]] * rng.randint(1, 4)
    if case == "flip":                                  # one wrong pair that only the check can find
        while True:
            pos = list(good)
            i = rng.randrange(1, len(pos) - 2)
            pos[i] = (pos[i] + rng.randint(1, 3)) % 4
            if decode(pos, station)[0] == "check":
                return pos
    if case == "cut":
        return good[:rng.randint(5, len(good) - 1)]
    if case == "knot":                                  # one symbol is there twice
        i = rng.randrange(2, len(good) - 2)
        return good[:i] + [good[i - 1]] + good[i:]
    turn = rng.randint(1, 3)                            # "opening": all steps are right but the first
    return [(p + turn) % 4 for p in good]


# ---- the other side of the wires ----
def calls(w, n):
    """Notes when the user asked for each exchange."""
    for k in range(n):
        while w.txn < k:
            yield ("c", ("*",), None)
        w.log["called"].append(w.t)


def ready_guard(w, plan):
    """Refuses an RDY that comes too early at once: the device could miss the frame and then wait for ever."""
    if w.level("RDY"):
        w.fail("exchange 0: RDY was high at the end of the setup, before transact was called")
    for k, (case, _, _) in enumerate(plan):
        yield from w.edge("RDY", "rise")
        yield from w.sleep(GRACE)
        if w.txn < k:
            w.fail(f"exchange {k} ({WORDS[case]}): RDY went high before transact was called for this exchange")


def sender(w, plan):
    for k, (case, pos, want) in enumerate(plan):
        yield from w.begun(k)
        yield from w.sleep(w.span(60, 260, 900))
        sent = {"first": None, "last": None, "over": False}
        w.log["sent"].append(sent)
        w.drive("SA", RING[pos[0]][0])
        w.drive("SB", RING[pos[0]][1])
        rise = w.t + 40
        for i, p in enumerate(pos):
            yield from w.until(rise)
            w.drive("CK", 1)
            if i == 0:
                sent["first"] = w.t + 1                 # tick at which the edge is on the wire
            fall = rise + w.span(40, 60, 100)
            yield from w.until(fall)
            w.drive("CK", 0)
            yield from w.until(fall + w.span(8, 14, 20))
            if i + 1 < len(pos):
                a, b = RING[pos[i + 1]]
                rise = fall + w.span(40, 60, 240)
            else:
                a, b = 0, 0
                sent["last"] = fall + 1
            w.drive("SA", a)
            w.drive("SB", b)
        yield from w.until(sent["last"] + QUIET_MIN - GRACE)
        if w.done >= k:
            w.fail(f"exchange {k} ({WORDS[case]}): transact returned before the frame was over, "
                   f"that is less than {QUIET_MIN} ticks after the last falling edge of CK")
        sent["over"] = True


def peers(w, txns):
    # every run: good frames to all and to the own station, damaged frames to all, the own and other stations
    to_good = ["all"] * 3 + ["own"] * 3
    to_damaged = ["all"] + ["own"] * 2 + ["other"] * 2
    w.rng.shuffle(to_good)
    w.rng.shuffle(to_damaged)
    order = list(zip(GOOD, to_good)) + [("other", "other")]
    order += zip(DAMAGED + (w.rng.choice(ONE_OF),), to_damaged)
    w.rng.shuffle(order)
    serial = w.rng.randrange(27)
    plan = []
    for k, ((case, whom), txn) in enumerate(zip(order, txns)):
        own = txn["station"]
        to = {"all": 0, "own": own, "other": w.rng.choice([s for s in range(1, 27) if s != own])}[whom]
        pos = make(case, w.rng, to, own, (serial + k) % 27)
        plan.append((case, pos, decode(pos, own)[1]))
    w.log.update(plan=plan, called=[], sent=[])
    return [calls(w, len(plan)), ready_guard(w, plan), sender(w, plan)]


# ---- verdict ----
def same(a, b):
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(same(a[x], b[x]) for x in a)
    return a == b


def is_damaged(r):
    return isinstance(r, dict) and r.get("result") == "damaged"


def check(w, txns, replies):
    plan, called, sent = w.log["plan"], w.log["called"], w.log["sent"]
    if w.trace["RDY"][0][1]:
        w.fail("exchange 0: RDY was high at the end of the setup, before transact was called")
    edges = [t for t, _ in w.edges("RDY")]              # rise, fall, rise, fall ...
    for k, (case, pos, want) in enumerate(plan):
        name = f"exchange {k} ({WORDS[case]})"
        if len(edges) <= 2 * k:
            w.fail(f"{name}: RDY did not go high, so the frame could not be sent")
        up = edges[2 * k]
        if k and up < sent[k - 1]["last"] + QUIET_MIN - GRACE:
            w.fail(f"{name}: RDY went high {up - sent[k - 1]['last']} ticks after the last falling edge of CK "
                   f"of the frame before, the minimum is {QUIET_MIN}")
        if up < called[k] - GRACE:
            w.fail(f"{name}: RDY went high before transact was called for this exchange")
        if len(sent) <= k or not sent[k]["over"]:       # the run ended while the frame was still going on
            w.fail(f"{name}: transact returned before the frame was over")
        first = sent[k]["first"]
        if len(edges) <= 2 * k + 1:
            w.fail(f"{name}: RDY did not go low after the first rising edge of CK")
        down = edges[2 * k + 1]
        if down < first - GRACE:
            w.fail(f"{name}: RDY went low before the first rising edge of CK")
        if down > first + RELEASE_MAX + GRACE:
            w.fail(f"{name}: RDY went low too late, {down - first} ticks after the first rising edge of CK, "
                   f"the maximum is {RELEASE_MAX}")
        got = replies[k]
        if not same(got, want):
            if is_damaged(want) and not is_damaged(got):
                why = "a damaged frame was not reported as damaged"
            elif is_damaged(got) and not is_damaged(want):
                why = "an intact frame was reported as damaged"
            elif want is None:
                why = "a frame for another station must give None"
            else:
                why = "the content is not what was sent"
            w.fail(f"{name}: wrong return value, {why}: got {got!r}, expected {want!r}")
    if len(edges) > 2 * len(plan):
        w.fail(f"after exchange {len(plan) - 1}: RDY went high again although no exchange was left")
