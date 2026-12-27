"""RINGSTEP: the peer (stage desk) and the verdict. See sheet.md."""

WIRES = {"PACE": "in", "P0": "in", "P1": "in", "READY": "out"}
IDLE = {"PACE": 0, "P0": 0, "P1": 0}
READY = "READY"
# Ten waits of GIVE_UP, all messages at their slowest (about 125,000), LAST_RETURN and the tail stay below this:
MAX_TICKS = 1_200_000
TAIL = 3000

GRACE = 2
GIVE_UP = 100_000
LAST_RETURN = 50_000
READY_OFF = 200
SILENCE = 800
TOP = 59048                                     # largest word: ten digits of base 3
LEVELS = ((0, 0), (0, 1), (1, 1), (1, 0))       # position -> P1, P0

CASES = ("travel", "profile", "dwell_all", "other", "halt", "reserved",
         "cut_kind", "cut_first", "cut_word", "cut_end")
# What the cuts after a closed kind word interrupt. Every run has a HALT, a reserved kind and one with a hoist word.
# HALT has a single word, so it cannot be cut inside a later one.
CUT_MIXES = ({"cut_first": "halt", "cut_word": "reserved", "cut_end": "hoist"},
             {"cut_first": "halt", "cut_word": "hoist", "cut_end": "reserved"},
             {"cut_first": "reserved", "cut_word": "hoist", "cut_end": "halt"})


def transactions(rng):
    return [{"hoist": h} for h in rng.sample(range(1, 81), len(CASES))]


# ---- building messages ----

def digits(value):
    out = [value % 3]
    while value >= 3:
        value //= 3
        out.append(value % 3)
    return out


def steps_of(words):
    """Steps of a complete message."""
    out = []
    for word in words:
        out += [x + 1 for x in digits(word)] + [0]
    return out + [0]


def addressed(rng, kind, hoist):
    """Words of a random message of kind 0, 1 or 2."""
    if kind == 0:
        return [0, hoist, rng.randint(0, TOP), rng.randint(1, 2186)]
    if kind == 1:
        return [1, hoist, rng.randint(0, 19682)]
    n = rng.randint(1, 6)
    return [2, hoist, n] + [rng.randint(0, TOP) for _ in range(n)]


def reserved(rng, fewest):
    return [rng.randint(4, 26)] + [rng.randint(0, TOP) for _ in range(rng.randint(fewest, 6))]


def plan(rng, case, hoist, mix):
    """Returns the steps to send, the pulses followed by a breath, the end (None, or PACE level of a cut), the result."""
    other = rng.choice([h for h in range(1, 81) if h != hoist])
    breaths, stop = set(), None
    if case == "travel":
        words = [0, hoist, rng.randint(0, TOP), rng.randint(1, 2186)]
    elif case == "profile":
        heights = [0, TOP, 19683] + [rng.randint(0, TOP) for _ in range(rng.randint(1, 3))]
        rng.shuffle(heights)
        words = [2, hoist, len(heights)] + heights
    elif case == "dwell_all":
        words = addressed(rng, 1, 0)
    elif case == "other":
        words = addressed(rng, rng.randint(0, 2), other)
    elif case == "reserved":
        words = reserved(rng, 0)
    else:                                       # "halt" and the cuts
        what = mix.get(case, "halt") if case != "cut_kind" else rng.choice(("halt", "reserved", "hoist"))
        if what == "halt":
            words = [3, rng.randint(0, 26)]
        elif what == "reserved":
            words = reserved(rng, 2)
        else:
            words = addressed(rng, rng.randint(0, 2), rng.choice((hoist, other)))
    steps = steps_of(words)
    closing = [i for i, s in enumerate(steps[:-1]) if s == 0]

    if case == "travel":
        breaths = {rng.choice(closing)}
    elif case == "profile":
        breaths = {closing[-1]}

    kind, rest = words[0], words[1:]
    if case == "cut_kind":                      # the kind word is not closed
        steps, stop = steps[:rng.randint(1, closing[0])], rng.randint(0, 1)
        kind, rest = None, []
    elif case == "cut_first":                   # the kind word is closed, the next word is not
        steps, stop = steps[:rng.randint(closing[0] + 1, closing[1])], rng.randint(0, 1)
        rest = []
    elif case == "cut_word":                    # inside a later word, PACE stays high
        j = rng.randint(2, len(words) - 1)
        steps, stop = steps[:rng.randint(closing[j - 1] + 2, closing[j])], 1
        rest = words[1:j]
    elif case == "cut_end":                     # only the final rest is missing, PACE stays low
        steps, stop = steps[:-1], 0

    if stop is not None:
        status = "cut"
    elif case == "reserved":
        status = "unknown"
    elif case == "other":
        status, rest = "other", []
    else:
        status = "cue"
    return steps, breaths, stop, {"status": status, "kind": kind, "words": rest}


# ---- the peer ----

def place(w, position):
    p1, p0 = LEVELS[position]
    w.drive("P1", p1)
    w.drive("P0", p0)


def wait_ready(w, k):
    end = (w.log["over"][k - 1] if k else w.t) + GIVE_UP + GRACE
    while w.txn < k or w.level("READY") == 0:
        if w.t >= end:
            w.fail("exchange %d: READY was not high within %d ticks after the end of the previous exchange"
                   % (k, GIVE_UP))
        yield from w.change(("*", "READY"), end - w.t)
    yield from w.begun(k)


def desk(w, plans):
    idle = 0                                    # tick at which the peer's wires are back to idle
    for k, (steps, breaths, stop, _) in enumerate(plans):
        yield from wait_ready(w, k)
        base = max(w.t, idle)
        positions, p = [], 0
        for s in steps:
            p = (p + s) % 4
            positions.append(p)
        lead = w.span(40, 60, 100)
        start = base + w.span(200, 400, 2000) - 1       # what is driven now is on the wire one tick later
        yield from w.until(start - lead)
        place(w, positions[0])
        yield from w.until(start)
        last = len(steps) - 1
        for i in range(len(steps)):
            rise = w.t
            w.drive("PACE", 1)                  # on the wire one tick later
            if i == 0:
                w.log["first"][k] = rise + 1
            if i == last and stop == 1:
                break
            hold, high = w.span(20, 30, 40), w.span(40, 50, 120)
            if i < last:
                yield from w.until(rise + hold)
                place(w, positions[i + 1])
            yield from w.until(rise + high)
            w.drive("PACE", 0)
            if i < last:
                yield from w.sleep(w.span(450, 500, 550) if i in breaths else w.span(40, 50, 120))
        if stop is None:
            w.log["over"][k] = w.t + 1
            w.log["early"][k] = w.done >= k
            yield from w.sleep(w.span(20, 60, 120))
        else:
            w.log["over"][k] = rise + 1 + SILENCE
            yield from w.until(rise + 1 + SILENCE - GRACE)
            w.log["early"][k] = w.done >= k
            yield from w.until(rise + w.span(900, 1100, 1500))
            w.drive("PACE", 0)
        place(w, 0)
        idle = w.t + 1
    last = len(plans) - 1
    while w.done < last:
        if w.t > w.log["over"][last] + LAST_RETURN + GRACE:
            w.fail("exchange %d: transact did not return within %d ticks after the end of the last exchange"
                   % (last, LAST_RETURN))
        yield from w.sleep(20)


def watch_ready(w):
    while True:
        t = yield from w.edge("READY", "rise")
        w.log["rises"].append((t, w.txn))


def peers(w, txns):
    cases = list(CASES)
    w.rng.shuffle(cases)
    if cases[-1].startswith("cut"):             # something must always follow a cut message
        i = next(i for i, c in enumerate(cases) if not c.startswith("cut"))
        cases[i], cases[-1] = cases[-1], cases[i]
    mix = w.rng.choice(CUT_MIXES)
    plans = [plan(w.rng, c, txn["hoist"], mix) for c, txn in zip(cases, txns)]
    w.log.update(cases=cases, want=[p[3] for p in plans], first={}, over={}, early={}, rises=[])
    return [watch_ready(w), desk(w, plans)]


# ---- the verdict ----

def same(a, b):
    if type(a) is not type(b):
        return False
    if isinstance(a, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    return a == b


def check(w, txns, replies):
    n = len(txns)
    first, over, rises = w.log["first"], w.log["over"], w.log["rises"]

    for k in range(n):
        want, got = w.log["want"][k], replies[k]
        head = "exchange %d (message to be reported as %r): wrong return value, " % (k, want["status"])
        if k not in first:
            head = "exchange %d (transact returned before any message was sent): wrong return value, " % k
        if not isinstance(got, dict):
            w.fail(head + "it must be a dict but is %r" % (got,))
        if set(got) != set(want):
            w.fail(head + "the keys must be status, kind and words but are %s" % sorted(map(str, got)))
        for key in ("status", "kind", "words"):
            if not same(got[key], want[key]):
                w.fail(head + "%s must be %r but is %r" % (key, want[key], got[key]))

    for k in range(n):
        if k not in first or w.log["early"].get(k, True):
            w.fail("exchange %d: transact returned before the exchange was over (%s)" % (
                k, "%d ticks after the last rising edge of PACE of a cut message" % SILENCE
                if w.log["want"][k]["status"] == "cut" else "falling edge of PACE after the last rest"))

    if w.trace["READY"][0][1] != 0:
        w.fail("before exchange 0: READY must be low from the end of the setup")
    falls = [t for t, v in w.edges("READY") if v == 0]
    for i, (t, begun) in enumerate(rises):
        if i >= n:
            w.fail("after exchange %d: READY went high again after the last exchange" % (n - 1))
        if begun < i:
            w.fail("exchange %d: READY went high before transact was called for it, or rose twice in the one before"
                   % i)
        if i and t < over[i - 1] - GRACE:
            w.fail("exchange %d: READY went high again %d ticks before the exchange was over"
                   % (i - 1, over[i - 1] - t))
        if i >= len(falls):
            w.fail("exchange %d: READY did not go low after the first rising edge of PACE" % i)
        if falls[i] < first[i]:
            w.fail("exchange %d: READY went low before the first rising edge of PACE" % i)
        if falls[i] > first[i] + READY_OFF + GRACE:
            w.fail("exchange %d: READY went low %d ticks after the first rising edge of PACE, the limit is %d"
                   % (i, falls[i] - first[i], READY_OFF))
    if len(rises) != n:
        w.fail("exchange %d: READY must rise exactly once in every exchange" % len(rises))
