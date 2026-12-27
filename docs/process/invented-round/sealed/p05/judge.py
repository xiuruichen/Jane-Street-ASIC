"""Test of the Selvedge link: plays the loom controller and judges the tension head."""

WIRES = {"CLK": "in", "P": "od", "Q": "od", "RDY": "out"}
IDLE = {"CLK": 0}
READY = "RDY"
MAX_TICKS = 1_200_000
TAIL = 3000

GRACE = 2
N = 12
MARK, BLANK = "M", "B"
ARG_ROWS = {3: 1, 5: 3, 10: 0}          # GAUGE, TARGET, HALT
CLAIM_MIN, CLAIM_MAX = 40, 150
CHANGE_MAX = 30
RDY_MAX = 400
QUIET = 600
MAX_CELLS = 37


# ---- coding ----
def nibbles12(v):
    return [v >> 8 & 15, v >> 4 & 15, v & 15]


def edge_bit(r, bits):
    return (sum(bits) + (r % 2 == 0)) % 2


def slants(cells, n, reply):
    out = []
    for j in range(5):
        x = 1 if reply else 0
        for r in range(n):
            x ^= cells[5 * r + (j + r) % 5]
        out.append(x)
    return out


def weave(rows, reply):
    """All cells between the two Marks."""
    cells = []
    for r, v in enumerate(rows):
        bits = [v >> 3 & 1, v >> 2 & 1, v >> 1 & 1, v & 1]
        cells += bits + [edge_bit(r, bits)]
    return cells + slants(cells, len(rows), reply)


def number(cells, r):
    b = cells[5 * r:5 * r + 4]
    return b[0] * 8 + b[1] * 4 + b[2] * 2 + b[3]


def unweave_request(cells):
    """The numbers of a good request, or None if it is damaged."""
    if BLANK in cells or len(cells) % 5 or len(cells) < 15:
        return None
    n = len(cells) // 5 - 1
    for r in range(n):
        if cells[5 * r + 4] != edge_bit(r, cells[5 * r:5 * r + 4]):
            return None
    if cells[5 * n:] != slants(cells, n, False):
        return None
    rows = [number(cells, r) for r in range(n)]
    if rows[1] in ARG_ROWS and ARG_ROWS[rows[1]] != n - 2:
        return None
    return rows


# ---- what a right device does ----
def result(status, kind, value, replied):
    return {"status": status, "kind": kind, "value": value, "replied": replied}


def expected(txn, cells, misses):
    """(rows of the reply or None, return value, new count of misses)"""
    rows = unweave_request(cells)
    if rows is None:
        return None, result("damaged", None, None, 0), min(15, misses + 1)
    head, kind, args = rows[0], rows[1], rows[2:]
    if head not in (txn["head"], 15):
        return None, result("foreign", None, head, 0), misses
    body = []
    if kind == 3:
        if args[0] < 2:
            code, value = 0, txn["peak"] if args[0] else txn["tension"]
            body = nibbles12(value)
        else:
            code, value = 2, args[0]
    elif kind == 5:
        value = args[0] << 8 | args[1] << 4 | args[2]
        near = min(max(value, txn["low"]), txn["high"])
        code = 0 if near == value else 2
        body = nibbles12(near)
    elif kind == 10:
        code, value = 0, None
    else:
        code, value = 1, None
    status = ("done", "unknown", "refused")[code]
    if head == 15:
        return None, result(status, kind, value, 0), misses
    return [txn["head"], code, misses] + body, result(status, kind, value, 1), 0


# ---- the exchanges ----
def transactions(rng):
    out = []
    for _ in range(N):
        tension = rng.randint(0, 4094)
        out.append({"head": rng.randint(0, 14), "tension": tension, "peak": rng.randint(tension + 1, 4095),
                    "low": rng.randint(64, 2047), "high": rng.randint(2048, 4031)})
    return out


def body_of(rng, case, txn):
    low, high = txn["low"], txn["high"]
    if case == "tension":
        return [3, 0]
    if case == "peak":
        return [3, 1]
    if case == "selector":
        return [3, rng.randint(2, 15)]
    if case == "in":
        return [5] + nibbles12(rng.choice([low, high, rng.randint(low, high), rng.randint(low, high)]))
    if case == "out":
        return [5] + nibbles12(rng.choice([low - 1, high + 1, rng.randint(0, low - 1), rng.randint(high + 1, 4095)]))
    if case == "halt":
        return [10]
    kind = rng.choice([v for v in range(16) if v not in ARG_ROWS])
    return [kind] + [rng.randint(0, 15) for _ in range(rng.randint(0, 3))]


def damage(rng, how, good):
    cells = list(good)
    n = len(cells) // 5 - 1
    if how == "row":                                    # two wrong bits in one row: only the slants show it
        r = rng.randrange(n)
        for c in rng.sample(range(5), 2):
            cells[5 * r + c] ^= 1
    elif how == "slant":                                # two wrong bits on one slant: only the edge bits show it
        r, c = rng.randrange(n - 1), rng.randrange(5)
        cells[5 * r + c] ^= 1
        cells[5 * (r + 1) + (c + 1) % 5] ^= 1
    elif rng.random() < 0.5:
        cells[rng.randrange(len(cells))] = BLANK
    else:
        while True:
            cells = good[:rng.randint(6, len(good) - 1)]
            if unweave_request(cells) is None:
                break
    return cells


def wrong_count(rng):
    """Kind and arguments with too few or too many argument rows. All check bits will be right."""
    if rng.random() < 0.5:
        kind, count = rng.choice([(3, 0), (5, 0), (5, 1), (5, 2)])
    else:
        kind, count = rng.choice([(3, 2), (3, 3), (10, 1), (10, 2), (10, 3)])
    args = [rng.randint(0, 15) for _ in range(count)]
    if kind == 3 and args:
        args[0] = rng.randint(0, 1)                     # a good selector: only the number of rows is wrong
    return [kind] + args


CASES = ("tension", "peak", "selector", "in", "out", "halt", "unknown")


def make_plan(rng, txns):
    # An unknown kind and a bad selector come in every run: one is sent to the device itself, the other to
    # head 15 or to a foreign head. What is left of these two gets any of the cases.
    own, other_odd = rng.sample(["unknown", "selector"], 2)
    odd_bodies = [other_odd, rng.choice(CASES)]
    rng.shuffle(odd_bodies)
    body_for = dict(zip(("all", "foreign"), odd_bodies))
    order = ["tension", "peak", "in", "out", "halt", own]
    rng.shuffle(order)
    silent = ["all", "foreign", "row", "slant", "hole", "count"]
    rng.shuffle(silent)
    for s in silent:                                    # never last: an answered request always follows
        order.insert(rng.randrange(len(order)), s)
    plan, misses = [], 0
    for case, txn in zip(order, txns):
        head = txn["head"]
        if case == "all":
            rows = [15] + body_of(rng, body_for[case], txn)
        elif case == "foreign":
            other = rng.choice([h for h in range(15) if h != head])
            rows = [other] + body_of(rng, body_for[case], txn)
        elif case == "count":
            rows = [head] + wrong_count(rng)
        elif case in ("row", "slant", "hole"):
            rows = [head] + body_of(rng, rng.choice(["tension", "peak", "in"]), txn)
        else:
            rows = [head] + body_of(rng, case, txn)
        cells = weave(rows, False)
        if case in ("row", "slant", "hole"):
            cells = damage(rng, case, cells)
        reply, ret, misses = expected(txn, cells, misses)
        plan.append({"cells": cells, "reply": reply, "ret": ret})
    return plan


# ---- the controller ----
def put(w, cell):
    for name, low in (("P", cell in (0, MARK)), ("Q", cell in (1, MARK))):
        if low:
            w.drive(name, 0)
        else:
            w.release(name)


def sample(w):
    return {(0, 1): 0, (1, 0): 1, (0, 0): MARK, (1, 1): BLANK}[w.level("P"), w.level("Q")]


def begin_times(w, txns):
    for k in range(len(txns)):
        while w.txn < k:
            yield from w.change("*")
        w.log["begin"].append(w.t)


def controller(w, txns):
    for k, plan in enumerate(w.log["plan"]):
        yield from w.begun(k)
        yield from w.sleep(w.span(100, 400, 2000))
        rec = {}
        w.log["recs"].append(rec)
        yield from send_request(w, plan["cells"], rec)
        yield from listen(w, k, plan["reply"] is None, rec)
        yield from w.sleep(QUIET)


def send_request(w, cells, rec):
    rec["start"] = w.t + 1
    put(w, MARK)
    yield from w.sleep(w.span(24, 40, 80))
    for i, cell in enumerate([MARK] + cells + [MARK]):
        if i:
            low, change = w.span(44, 50, 80), w.span(8, 12, 20)
            yield from w.sleep(change)
            put(w, cell)
            yield from w.sleep(low - change)
        w.drive("CLK", 1)
        if i == 0:
            rec["rise"] = w.t + 1
        yield from w.sleep(w.span(44, 50, 80))
        w.drive("CLK", 0)
    rec["fall"] = w.t + 1
    yield from w.sleep(w.span(8, 12, 20))
    put(w, BLANK)
    yield from w.sleep(1)


def listen(w, k, silent, rec):
    limit = rec["fall"] + QUIET
    while w.level("P") or w.level("Q"):
        if silent and not (w.level("P") and w.level("Q")):
            break
        if w.t >= limit:
            break
        yield from w.change(("P", "Q"), limit - w.t)
    if silent:
        if not (w.level("P") and w.level("Q")):
            w.fail("exchange %d: the device pulled a rail after a request that must get no reply" % (k + 1))
        rec["end"] = rec["fall"]
        return
    if w.level("P") or w.level("Q"):
        w.fail("exchange %d: no claim: the device did not pull both rails low within %d ticks after the request"
               % (k + 1, QUIET))
    rec["falls"], got = [], []
    yield from w.sleep(w.span(60, 90, 200) - 1)
    while True:
        w.drive("CLK", 1)
        yield from w.sleep(1)
        got.append(sample(w))
        yield from w.sleep(w.span(44, 50, 80) - 1)
        w.drive("CLK", 0)
        rec["falls"].append(w.t + 1)
        if len(got) > 1 and got[-1] == MARK:
            break
        if len(got) >= MAX_CELLS:
            w.fail("exchange %d: the reply has no closing Mark within %d cells" % (k + 1, MAX_CELLS))
        yield from w.sleep(w.span(44, 50, 80))
    rec["got"] = got
    rec["end"] = w.t + 1


def peers(w, txns):
    w.log["plan"] = make_plan(w.rng, txns)
    w.log["recs"], w.log["begin"] = [], []
    return [begin_times(w, txns), controller(w, txns)]


# ---- the verdict ----
def check(w, txns, replies):
    plan, recs = w.log["plan"], w.log["recs"]
    for k in range(len(txns)):
        if k >= len(recs):
            w.fail("exchange %d did not take place: transact returned before the controller could send its request"
                   % (k + 1))
        if "end" not in recs[k]:
            w.fail("exchange %d was not over when transact returned" % (k + 1))
    check_rdy(w, recs)
    for name in ("P", "Q"):
        check_rail(w, name, recs)
    for k, p in enumerate(plan):
        if p["reply"] is not None:
            check_reply(w, k + 1, recs[k]["got"], p["reply"])
    for k, p in enumerate(plan):
        if k >= len(replies) or replies[k] != p["ret"]:
            w.fail("exchange %d: transact returned %r, but %r is right"
                   % (k + 1, replies[k] if k < len(replies) else None, p["ret"]))


def check_rdy(w, recs):
    if w.trace["RDY"][0][1] != 0:
        w.fail("before exchange 1: RDY is not low after setup")
    rises = [t for t, v in w.edges("RDY") if v]
    falls = [t for t, v in w.edges("RDY") if not v]
    for k, rec in enumerate(recs):
        if k >= len(rises):
            w.fail("exchange %d: RDY did not go low and high again for this exchange" % (k + 1))
        if rises[k] < w.log["begin"][k] - GRACE:
            w.fail("exchange %d: RDY went high before transact was called for it" % (k + 1))
        if k and rises[k] < recs[k - 1]["end"] - GRACE:
            w.fail("exchange %d: RDY went high again before the exchange was over" % k)
        if k >= len(falls):
            w.fail("exchange %d: RDY never went low" % (k + 1))
        if falls[k] < rec["start"] - GRACE:
            w.fail("exchange %d: RDY fell before the request began" % (k + 1))
        if falls[k] > rec["rise"] + RDY_MAX + GRACE:
            w.fail("exchange %d: RDY went low %d ticks after the first rise of CLK, at most %d are allowed"
                   % (k + 1, falls[k] - rec["rise"], RDY_MAX))
    if len(rises) > len(recs):
        w.fail("after exchange %d: RDY went high once more than there are exchanges" % len(recs))


def check_rail(w, name, recs):
    drives = w.drives[name]
    if drives[0][1] is not None:
        w.fail("before exchange 1: the device pulls %s after setup" % name)
    claimed = set()
    for t, level in drives[1:]:
        k = sum(1 for r in recs if r["start"] <= t) - 1
        if k < 0:
            w.fail("before exchange 1: the device pulled %s without a request" % name)
        rec, label = recs[k], "exchange %d" % (k + 1)
        if t < rec["fall"]:
            w.fail("%s: the device pulled %s or let it go during the request" % (label, name))
        if "falls" not in rec:
            w.fail("%s: the device pulled %s though there must be no reply" % (label, name))
        if k not in claimed:                            # the first change after the request is the claim
            claimed.add(k)
            late = t - rec["fall"]
            if not CLAIM_MIN - GRACE <= late <= CLAIM_MAX + GRACE:
                w.fail("%s: claim: %s fell %d ticks after the last fall of CLK, allowed are %d to %d"
                       % (label, name, late, CLAIM_MIN, CLAIM_MAX))
            continue
        before = [f for f in rec["falls"] if f <= t + GRACE]
        if not before:
            w.fail("%s: the device did not hold %s low for the whole first Mark of the reply" % (label, name))
        if t - before[-1] > CHANGE_MAX + GRACE:
            w.fail("%s: the device changed %s %d ticks after CLK fell, at most %d are allowed"
                   % (label, name, t - before[-1], CHANGE_MAX))
    if drives[-1][1] is not None:
        w.fail("exchange %d: the device did not let %s go at the end" % (len(recs), name))
    for k, rec in enumerate(recs):                      # let go in time after every reply
        if "falls" in rec:
            level = None
            for t, v in drives:
                if t > rec["end"] + CHANGE_MAX + GRACE:
                    break
                level = v
            if level is not None:
                w.fail("exchange %d: the device still pulls %s more than %d ticks after CLK fell for the last time"
                       % (k + 1, name, CHANGE_MAX))


def check_reply(w, x, got, rows):
    if got[0] != MARK:
        w.fail("exchange %d: the reply does not begin with a Mark" % x)
    cells = got[1:-1]
    if BLANK in cells:
        w.fail("exchange %d: cell %d of the reply is Blank" % (x, cells.index(BLANK) + 1))
    n = len(rows)
    if len(cells) != 5 * (n + 1):
        w.fail("exchange %d: the reply has %d cells between its Marks, but %d are right" % (x, len(cells), 5 * (n + 1)))
    for r in range(n):
        if cells[5 * r + 4] != edge_bit(r, cells[5 * r:5 * r + 4]):
            w.fail("exchange %d: the edge bit of row %d of the reply is wrong" % (x, r))
    if cells[5 * n:] != slants(cells, n, True):
        w.fail("exchange %d: the slant row of the reply is wrong" % x)
    names = ("head row", "code row", "misses row", "first value row", "second value row", "third value row")
    for r in range(n):
        if number(cells, r) != rows[r]:
            w.fail("exchange %d: the reply's %s holds %d, but %d is right" % (x, names[r], number(cells, r), rows[r]))
