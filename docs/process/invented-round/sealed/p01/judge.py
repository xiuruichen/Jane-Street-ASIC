"""Test for a Castwalk device. The peer is the knitting carriage: it listens and acknowledges."""
from wires import Fail  # noqa: F401  (raised through w.fail)

WIRES = {"L0": "out", "L1": "out", "L2": "out", "STEP": "out", "TOOK": "in"}
IDLE = {"TOOK": 0}
READY = None
MAX_TICKS = 1_200_000
TAIL = 3000

LANES = ("L0", "L1", "L2")
GIVE_UP = 150_000
GRACE = 2
HOLD, SETUP, PACE = 20, 40, 60
OPEN = {"knit": 5, "rack": 6, "halt": 7}


# ---- what the user asks for ----
def transactions(rng):
    def other(*not_these):
        while True:
            b = rng.randint(0, 255)
            if b not in not_these:
                return b

    def knit(course, needles):
        return {"kind": "knit", "yarn": rng.randint(0, 3), "course": course, "needles": needles}

    a = other()
    b = other(a)
    c = other(b)
    runs = [a, a, a, b, b, c]                       # twins, also several in a row
    plain = [0x1B]                                  # neighbours always differ
    while len(plain) < 8:
        plain.append(other(plain[-1]))
    p = other()
    q = other(p)
    weave = [p, q, p, q, q]                         # equal bytes that are not neighbours
    out = [
        knit(0, runs),
        knit(rng.randint(1024, 4095), plain),
        knit(rng.randint(1, 63), [other()]),
        knit(rng.randint(64, 1023), weave),
        {"kind": "rack", "offset": -3},             # odd count, the close lands on position 0
        {"kind": "rack", "offset": 0},
        {"kind": "rack", "offset": rng.randint(16, 60)},
        {"kind": "rack", "offset": -rng.randint(4, 60)},
        {"kind": "halt", "reason": rng.randint(12, 15), "wait": rng.randint(0, 3)},     # even count, never ends on 0
        {"kind": "halt", "reason": rng.randint(0, 3), "wait": rng.randint(4, 15)},      # odd count
        {"kind": "halt", "reason": rng.randint(4, 11), "wait": rng.randint(256, 600)},
    ]
    rng.shuffle(out)
    return out


# ---- what must appear on the wires ----
def _number(v):
    crumbs = [v % 4]
    while v >= 4:
        v //= 4
        crumbs.append(v % 4)
    return crumbs


def plan(txn):
    """[(name of the step, position)] without the home edge, and the number of twins."""
    kind, twins = txn["kind"], 0
    moves = [("open", OPEN[kind])]

    def crumbs(field, values):
        moves.extend(("%s, crumb %d" % (field, i), v + 1) for i, v in enumerate(values))

    def knot():
        moves.append(("knot", 5))

    if kind == "knit":
        crumbs("yarn", [txn["yarn"]])
        knot()
        crumbs("course", _number(txn["course"]))
        knot()
        last = None
        for i, b in enumerate(txn["needles"]):
            if b == last:
                moves.append(("twin for needles byte %d" % i, 6))
                twins += 1
            else:
                crumbs("needles byte %d" % i, [b >> s & 3 for s in (0, 2, 4, 6)])
            last = b
    elif kind == "rack":
        crumbs("side", [1 if txn["offset"] < 0 else 0])
        knot()
        crumbs("distance", _number(abs(txn["offset"])))
    else:
        crumbs("reason", [txn["reason"] & 3, txn["reason"] >> 2])
        knot()
        crumbs("wait", _number(txn["wait"]))
    moves.append(("close", 7))
    pos, steps = 0, []
    for name, advance in moves:
        pos = (pos + advance) % 8
        steps.append((name, pos))
    return steps, twins


# ---- the carriage ----
def _step_edge(w, k, level, since):
    """Wait until STEP has this level. w.log["want"] says what is missing if it does not come."""
    end = since + GIVE_UP
    while w.level("STEP") != level:
        if w.txn > k or w.t >= end:
            w.fail(w.log["want"])
        yield from w.change(("STEP", "*"), end - w.t)


def _edges(txn):
    """The plan of a message, with the home edge if there is one."""
    steps, _ = plan(txn)
    return steps + [("home edge", 0)] if len(steps) % 2 else steps


def _returned(w, k):
    """Wait until transact has returned for exchange k; the wires must be idle at that moment."""
    while w.done < k:
        if (yield from w.edge("STEP", "any", 1)) is not None:
            w.fail("exchange %d: STEP moved again after the message was complete" % k)
    for n in LANES:
        # if the next exchange was begun in this very tick, its lanes may already move
        if w.level_at(n, w.t - 1) if w.txn > k else w.level(n):
            w.fail("exchange %d: lane %s was not back at its idle level 0 when transact returned" % (k, n))


def carriage(w, txns):
    log = w.log
    log["begin"], log["steps"], log["heard"] = [], [], 0
    # three stalls in every run: at an open, inside a message, and at the last STEP edge of a message
    first, inner, final = w.rng.sample(range(len(txns)), 3)
    stalls = {first: 0,
              inner: w.rng.randint(1, len(_edges(txns[inner])) - 2),
              final: len(_edges(txns[final])) - 1}
    for k, txn in enumerate(txns):
        log["want"] = "exchange %d: no message was sent" % k
        while w.txn < k:
            got = yield from w.change(("*", "STEP"))
            if w.txn < k and got == "STEP":
                w.fail("STEP moved before exchange %d was asked for, while no exchange was running" % k)
        log["begin"].append(w.t)
        rows = []
        log["steps"].append(rows)
        for j, (name, pos) in enumerate(_edges(txn)):
            label = name if name == "home edge" else "step %d (%s)" % (j + 1, name)
            if name == "home edge":
                log["want"] = "exchange %d: the home edge is missing after an odd number of steps" % k
            elif j:
                log["want"] = "exchange %d: the message stops before %s" % (k, label)
            level = 1 - j % 2
            yield from _step_edge(w, k, level, rows[-1][2] if rows else w.t)    # from the TOOK edge or the call
            t = w.t
            seen = sum(w.level(n) << i for i, n in enumerate(LANES))
            if seen != pos:
                w.fail("exchange %d: %s shows position %d on the lanes instead of %d" % (k, label, seen, pos))
            log["want"] = "exchange %d: transact returned before %s was acknowledged" % (k, label)
            if stalls.get(k) == j:
                wait = w.span(20000, 30000, 40000)
            elif j == 0:
                wait = w.span(30, 2000, 12000)
            else:
                wait = w.span(30, 300, 900)
            if (yield from w.edge("STEP", "any", wait - 1)) is not None:
                w.fail("exchange %d: STEP moved again before %s was acknowledged" % (k, label))
            if w.done >= k:
                w.fail(log["want"])
            w.drive("TOOK", level)
            rows.append((label, t, w.t + 1))        # the new level is on the wire from the next tick on
        log["heard"] = k + 1
        yield from _returned(w, k)
    yield from w.edge("STEP")
    w.fail("STEP moved after the message of exchange %d, the last one, was complete" % (len(txns) - 1))


def peers(w, txns):
    return [carriage(w, txns)]


# ---- the verdict ----
def check(w, txns, replies):
    log = w.log
    if log["heard"] < len(txns):
        w.fail(log["want"])
    begin = log["begin"]
    moves = sorted((t, n) for n in LANES for t, _ in w.edges(n))

    def once(k, t0, t1, where):
        names = [n for t, n in moves if t0 <= t < t1]
        for n in LANES:
            if names.count(n) > 1:
                w.fail("exchange %d: lane %s changes more than once %s" % (k, n, where))

    for n in LANES + ("STEP",):
        if w.trace[n][0][1] or w.edges(n, 0, begin[0]):
            w.fail("%s was not at its idle level 0 before exchange 0 was asked for" % n)

    for k in range(len(txns)):
        end = begin[k + 1] if k + 1 < len(txns) else 1 << 60
        free, took = begin[k], None                 # start of the time in which lanes may change
        for label, s, a in log["steps"][k]:
            for t, n in moves:
                if s - SETUP + GRACE < t <= s and t >= begin[k]:
                    w.fail("exchange %d: lane %s settled only %d ticks before the STEP edge of %s, the setup minimum is %d"
                           % (k, n, s - t, label, SETUP))
                if s < t < a:
                    w.fail("exchange %d: lane %s was not held, it changed before %s was acknowledged" % (k, n, label))
                if a <= t < a + HOLD - GRACE:
                    w.fail("exchange %d: lane %s was held only %d ticks after the TOOK edge of %s, the minimum is %d"
                           % (k, n, t - a, label, HOLD))
            if took is not None and s - took < PACE - GRACE:
                w.fail("exchange %d: the STEP edge of %s came %d ticks after the TOOK edge before it, the pace minimum is %d"
                       % (k, label, s - took, PACE))
            once(k, free, s + 1, "before the STEP edge of %s" % label)
            free = took = a
        once(k, free, end, "after the end of the message")
        for n in LANES + ("STEP",):
            level = w.level(n) if k + 1 == len(txns) else w.level_at(n, end - 1)
            if level:
                w.fail("exchange %d: %s was not back at its idle level 0 after transact returned" % (k, n))

    for k, txn in enumerate(txns):
        steps, twins = plan(txn)
        want = {"steps": len(steps), "twins": twins}
        if k >= len(replies) or not isinstance(replies[k], dict) or replies[k] != want:
            got = replies[k] if k < len(replies) else None
            w.fail("exchange %d: transact returned %r instead of %r" % (k, got, want))
