"""Test of the Emberline kiln zone link. Plays the zone head (the peer)."""
import wires

WIRES = {"CK": "out", "T1": "out", "T0": "out", "HAVE": "in", "S1": "in", "S0": "in"}
IDLE = {"HAVE": 0, "S1": 0, "S0": 0}
READY = None
MAX_TICKS = 1_200_000
TAIL = 3000

GRACE = 2
GIVE_UP = 100_000       # ten of these and ten of the longest exchanges fit into MAX_TICKS
WEIGHTS = (3, 5, 11, 13)
TAKE, TRIP, AGAIN, VOID = 0xC1, 0xC2, 0xC4, 0xC8

# What the peer replies, first and (after AGAIN) second. Every run contains all of them, in random order.
PLANS = [
    ("edge",),              # highest reading equals the ceiling
    ("trip",),
    ("refuse_late",),       # refusal after nearly the longest allowed preparation
    ("silent",),
    ("nine", "take"),           # 9 digits, right check number, b1 is not a refusal
    ("short", "refuse"),
    ("long", "trip"),
    ("count", "silent"),        # fewer readings than requested, consistent in itself
    ("foreign", "unknown"),     # check number of another request; then full length, right check number, unknown b1
    ("other_count", "flip"),    # full length, right check number, b1 names another count; then one wrong digit
]


def transactions(rng):
    counts = [1, 2, 3, 4, 5, 6, 7, 8, rng.randint(2, 8), rng.randint(2, 8)]
    rng.shuffle(counts)
    return [{"zone": rng.randint(0, 15), "ticket": rng.randint(0, 15), "count": n,
             "soak": rng.randint(0, 255), "ceiling": rng.randint(40, 220)} for n in counts]


# ---- numbers ----
def check_number(data, start):
    return 1023 - (start + sum(WEIGHTS[i % 4] * b for i, b in enumerate(data))) % 1024


def to_digits(data, check):
    out = [(b >> s) & 3 for b in data for s in (6, 4, 2, 0)]
    return out + [(check >> s) & 3 for s in (8, 6, 4, 2, 0)]


def number(digits):
    v = 0
    for q in digits:
        v = 4 * v + q
    return v


def make_readings(rng, n, ceiling, kind):
    if kind == "trip":
        p = rng.randrange(n)
        return ([rng.randint(0, ceiling) for _ in range(p)] + [rng.randint(ceiling + 1, 255)]
                + [rng.randint(0, 255) for _ in range(n - p - 1)])
    r = [rng.randint(0, ceiling) for _ in range(n)]
    if kind == "edge":
        r[rng.randrange(n)] = ceiling
    return r


def make_reply(rng, kind, n, ceiling, start):
    """Returns digits, whether HAVE falls with the last one, and what a right device makes of it."""
    if kind in ("refuse", "refuse_late"):
        reason = rng.randint(0, 15)
        data = [0x50 + reason]
        return to_digits(data, check_number(data, start)), True, ("refused", reason)
    if kind in ("take", "edge", "trip"):
        r = make_readings(rng, n, ceiling, kind)
        data = [0xA0 + n] + r
        return to_digits(data, check_number(data, start)), True, (("trip" if kind == "trip" else "take"), r)
    # damaged replies
    m = rng.randint(1, n - 1) if kind == "count" else n
    data = [0xA0 + m] + make_readings(rng, m, ceiling, "take")
    if kind == "other_count":
        data[0] = 0xA0 + rng.choice([c for c in range(1, 9) if c != n])
    elif kind == "unknown":
        data[0] = 16 * rng.choice([u for u in range(16) if u != 0xA]) + n
    elif kind == "nine":
        data = [16 * rng.choice([u for u in range(16) if u != 5]) + rng.randint(0, 15)]
    if kind == "foreign":
        start = (start + rng.randint(1, 1023)) % 1024
    digits = to_digits(data, check_number(data, start))
    if kind == "flip":
        i = rng.randrange(len(digits))
        digits[i] = (digits[i] + rng.randint(1, 3)) % 4
    elif kind == "short":
        digits = digits[:rng.randint(3, len(digits) - 1)]
    return digits, kind != "long", ("damaged", kind)


# ---- the peer ----
def in_range(w, k, what, ticks, lo, hi):
    if not lo - GRACE <= ticks <= hi + GRACE:
        w.fail("exchange %d: %s %d ticks, allowed are %d to %d" % (k, what, ticks, lo, hi))


def listen(w, k, name, count, rise):
    """Receives a message of the device whose opening pulse rose at tick ``rise``. Returns digits and last fall."""
    if w.level("T1") or w.level("T0"):
        w.fail("exchange %d: the T lanes are not 0 when the opening pulse of the %s begins" % (k, name))
    fall = yield from w.edge("CK", "fall", 600)
    if fall is None:
        w.fail("exchange %d: clock CK stays high in the opening pulse of the %s" % (k, name))
    in_range(w, k, "opening pulse of clock CK in the %s lasts" % name, fall - rise, 84, 108)
    state, digits = 0, []
    for i in range(count):
        rise = yield from w.edge("CK", "rise", 600)
        if rise is None:
            w.fail("exchange %d: the %s stops after %d of %d digits, no clock" % (k, name, i, count))
        in_range(w, k, "clock CK low before digit %d of the %s lasts" % (i + 1, name), rise - fall, 22, 38)
        w.log["windows"].append((fall - GRACE, rise - 10 + GRACE))
        new = 2 * w.level("T1") + w.level("T0")
        digits.append((new - state - 1) % 4)
        state = new
        fall = yield from w.edge("CK", "fall", 600)
        if fall is None:
            w.fail("exchange %d: clock CK stays high in digit %d of the %s" % (k, i + 1, name))
        in_range(w, k, "clock CK high in digit %d of the %s lasts" % (i + 1, name), fall - rise, 22, 38)
    w.log["windows"].append((fall - GRACE, fall + 40 + GRACE))
    w.log["rests"].append((k, name, fall + 40 + GRACE))
    return digits, fall


def compare(w, k, name, digits, data, start):
    """The message must hold these bytes and the right check number."""
    for i, b in enumerate(data):
        got = number(digits[4 * i:4 * i + 4])
        if got != b:
            w.fail("exchange %d: %s byte %d is 0x%02X, expected 0x%02X" % (k, name, i + 1, got, b))
    want, got = check_number(data, start), number(digits[4 * len(data):])
    if got != want:
        w.fail("exchange %d: check field of the %s is %d, expected %d" % (k, name, got, want))


def lanes_to_rest(w, tick):
    yield from w.until(tick - 1)
    w.drive("S1", 0)
    w.drive("S0", 0)


def have_to_rest(w, tick):
    yield from w.until(tick - 1)
    w.drive("HAVE", 0)


def say(w, k, digits, ends):
    """Lets the device clock a reply. HAVE has just been raised. Returns the last fall of CK."""
    state, before = 0, w.t + 1
    for i, q in enumerate(digits):
        rise = yield from w.edge("CK", "rise", 600)
        if rise is None:
            w.fail("exchange %d: no clock for digit %d of the reply, which has %d" % (k, i + 1, len(digits)))
        if i == 0:
            in_range(w, k, "HAVE rise to the first clock CK rise of the reply takes", rise - before, 30, 200)
        else:
            in_range(w, k, "clock CK low before digit %d of the reply lasts" % (i + 1), rise - before, 22, 38)
        yield from w.sleep(w.span(3, 8, 13) - 1)
        if not w.level("CK"):
            w.fail("exchange %d: clock CK high in digit %d of the reply is shorter than 22 ticks" % (k, i + 1))
        state = (state + q + 1) % 4
        w.drive("S1", state >> 1)
        w.drive("S0", state & 1)
        if ends and i == len(digits) - 1:
            w.drive("HAVE", 0)
        before = yield from w.edge("CK", "fall", 600)
        if before is None:
            w.fail("exchange %d: clock CK stays high in digit %d of the reply" % (k, i + 1))
        in_range(w, k, "clock CK high in digit %d of the reply lasts" % (i + 1), before - rise, 22, 38)
    w.add_peer(lanes_to_rest(w, before + w.span(30, 45, 60)))
    return before


def zone_head(w, txns):
    log, plans = w.log, list(PLANS)
    w.rng.shuffle(plans)
    one = [t["count"] for t in txns].index(1)           # the only exchange with count 1: "count" needs at least 2
    if plans[one][0] == "count":
        other = (one + 1) % len(plans)
        plans[one], plans[other] = plans[other], plans[one]
    end = None
    for k, txn in enumerate(txns):
        yield from w.begun(k)
        if w.edges("CK", 0 if end is None else end + 1, w.t):
            w.fail("exchange %d: extra clock edge on CK before the exchange was asked for" % k
                   if end is None else "exchange %d: extra clock edge on CK after the end of the exchange" % (k - 1))
        rise = yield from w.wait("CK", 1, GIVE_UP)
        if rise is None:
            w.fail("exchange %d: never started, no clock within %d ticks" % (k, GIVE_UP))
        if end is not None and rise - end < 100 - GRACE:
            w.fail("exchange %d: begins %d ticks after the one before, at least 100 are required" % (k, rise - end))
        log["started"] = k + 1

        n = txn["count"]
        digits, end = yield from listen(w, k, "request", 17, rise)
        data = [0x60 + txn["zone"], 16 * n + txn["ticket"], txn["soak"]]
        compare(w, k, "request", digits, data, 77)
        start = check_number(data, 77)

        result = {"status": "silent", "readings": [], "reason": None, "repeats": 0}
        for attempt, kind in enumerate(plans[k]):
            if kind == "silent":
                rise = yield from w.edge("CK", "rise", 4000)
                if rise is None or w.txn > k:           # a rise after the next call belongs to the next exchange
                    w.fail("exchange %d: no closing pulse of clock CK, though HAVE stayed low" % k)
                in_range(w, k, "the closing pulse of clock CK begins after the last CK fall by", rise - end, 2500, 3500)
                end = yield from w.edge("CK", "fall", 600)
                if end is None:
                    w.fail("exchange %d: clock CK stays high in the closing pulse" % k)
                in_range(w, k, "the closing pulse of clock CK lasts", end - rise, 84, 108)
                break
            delay = w.span(2300, 2350, 2400) if kind == "refuse_late" else w.span(200, 900, 2400)
            if (yield from w.edge("CK", "any", end + delay - 1 - w.t)) is not None:
                w.fail("exchange %d: extra clock edge on CK before HAVE was raised" % k)
            reply, ends, (status, value) = make_reply(w.rng, kind, n, txn["ceiling"], start)
            w.drive("HAVE", 1)
            end = yield from say(w, k, reply, ends)
            if status == "refused":
                result.update(status=status, reason=value)
                break
            if status == "take":
                want = [TAKE, max(value)]
            elif status == "trip":
                want = [TRIP, next(i for i, r in enumerate(value) if r > txn["ceiling"])]
            else:
                want = [VOID if attempt else AGAIN, len(reply)]
            rise = yield from w.edge("CK", "rise", 1000)
            if rise is None:
                w.fail("exchange %d: no verdict after the reply" % k)
            in_range(w, k, "the verdict begins after the reply by", rise - end, 40, 140)
            if not ends:
                w.add_peer(have_to_rest(w, rise + w.span(10, 30, 60)))
            digits, end = yield from listen(w, k, "verdict", 13, rise)
            compare(w, k, "verdict", digits, want, start)
            if status != "damaged":
                result.update(status=status, readings=value)
                break
            if attempt:
                result["status"] = "damaged"
            else:
                result["repeats"] = 1
        log["results"].append(result)
        log["end"] = end


def peers(w, txns):
    w.log.update(windows=[], rests=[], results=[], started=0, end=0)
    return [zone_head(w, txns)]


# ---- after the run ----
def check(w, txns, replies):
    log = w.log
    done = len(log["results"])
    if done < len(txns):
        if log["started"] > done:
            w.fail("exchange %d: broken off before its end, clock CK stopped" % done)
        w.fail("exchange %d: never started, no clock" % done)
    if w.edges("CK", log["end"] + 1):
        w.fail("exchange %d: extra clock edge on CK after the end of the exchange" % (len(txns) - 1))
    if w.trace["CK"][0][1]:
        w.fail("before exchange 0: CK is not 0 after the setup")

    for name in ("T1", "T0"):
        if w.trace[name][0][1]:
            w.fail("before exchange 0: the T lanes are not 0 after the setup")
        windows, i = log["windows"], 0
        for t, _ in w.edges(name):
            while i < len(windows) and windows[i][1] < t:
                i += 1
            if i == len(windows) or t < windows[i][0]:
                k = max([j for j, _, r in log["rests"] if r <= t], default=0)
                w.fail("exchange %d or the next: the T lanes change (%s at tick %d) where they must be steady"
                       % (k, name, t))
        for k, message, t in log["rests"]:
            if w.level_at(name, t):
                w.fail("exchange %d: the T lanes are not back at 0 within 40 ticks after the %s" % (k, message))

    if len(replies) != len(txns):
        w.fail("exchange %d: transact returned nothing" % len(replies))
    for k, (got, want) in enumerate(zip(replies, log["results"])):
        if not isinstance(got, dict) or set(got) != set(want):
            w.fail("exchange %d: transact returned %r, expected a dict with the keys status, readings, reason, repeats"
                   % (k, got))
        for key in ("status", "readings", "reason", "repeats"):
            if got[key] != want[key]:
                w.fail("exchange %d: transact returned %s = %r, expected %r" % (k, key, got[key], want[key]))
