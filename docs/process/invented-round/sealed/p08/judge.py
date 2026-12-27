"""PARLEY: the load (peer) and the verdict on the station (device under test)."""

WIRES = {"LINE": "bidir0", "GATE": "out"}
IDLE = {}
READY = None
MAX_TICKS = 1_200_000
TAIL = 3000

GRACE = 2
GIVE_UP = 100_000                               # nine of these and nine longest exchanges fit into MAX_TICKS
HERALD, HERALD_TOL = 240, 20
LENGTHS, LENGTH_TOL = (60, 100, 140), 12        # S, M, L
RELEASE = (20, 40, 60)
ANSWER = (200, 600, 2000)
VERDICT_MIN, VERDICT_MAX = 150, 480
GATE_MIN, GATE_MAX = 200, 400
PULSE_TOL = 20
PAUSE = 300
EARLY_DRIVE = 40
START, POLY = 0x5C, 0xCD
FIRST_TURN = 13

CASES = ("full", "full_equal", "trim", "trim", "trim_equal", "defer", "defer_one", "cold", "warm")
OUTCOMES = ("full", "trimmed", "deferred")


# ---- coding ----
def to_bits(value, n):
    return [(value >> i) & 1 for i in range(n)]


def to_int(bits):
    return sum(b << i for i, b in enumerate(bits))


def check_of(bits, start):
    r = start
    for b in bits:
        x = (r ^ b) & 1
        r >>= 1
        if x:
            r ^= POLY
    return r


# ---- what the user asks ----
def transactions(rng):
    # ceilings that read differently backwards, so that a wrong bit order always shows
    usable = [c for c in range(20, 236) if to_int(to_bits(c, 8)[::-1]) != c]
    return [{"slot": rng.randint(0, 15), "ceiling": c} for c in rng.sample(usable, len(CASES))]


def make_bid(rng, case, c):
    if case == "cold":
        return {"heat": -rng.randint(1, 128)}
    if case == "warm":
        return {"heat": rng.randint(0, 127)}
    soft = rng.randint(0, 15)
    if case == "full":
        most = rng.randint(1, c - 1)
        least = rng.randint(1, most)
    elif case == "full_equal":
        most, least, soft = c, rng.randint(1, c), 15
    elif case == "trim":
        most, least = rng.randint(c + 1, 255), rng.randint(1, c - 1)
    elif case == "trim_equal":
        most, least, soft = rng.randint(c + 1, 255), c, 0
    else:
        least = c + 1 if case == "defer_one" else rng.randint(c + 2, 255)
        most = rng.randint(least, 255)
    return {"most": most, "least": least, "soft": soft}


def settle(bid, c):
    if bid["most"] <= c:
        return 0, bid["most"]
    if bid["least"] <= c:
        return 1, c
    return 2, bid["least"] - c


# ---- the peer ----
def not_returned(w, k):
    """Called only at moments when exchange k cannot have ended yet, whatever the device does within its tolerances."""
    if w.done >= k:
        w.fail("exchange %d: transact returned before the exchange had ended" % k)


def hear(w, k, what, first, count):
    """Reads a message of the device whose first edge was at ``first``. Returns its bits and the tick of its last edge."""
    t = yield from w.edge("LINE", "any", HERALD + HERALD_TOL + GRACE + 1)
    if t is None or abs(t - first - HERALD) > HERALD_TOL + GRACE:
        w.fail("exchange %d: the herald of %s lasts %s ticks, allowed are %d to %d" % (
            k, what, "too many" if t is None else t - first, HERALD - HERALD_TOL, HERALD + HERALD_TOL))
    prev, last, bits = 2, t, []
    for i in range(1, count + 1):
        not_returned(w, k)
        t = yield from w.edge("LINE", "any", 400)
        if t is None:
            w.fail("exchange %d: %s stops in interval %d of %d" % (k, what, i, count))
        size = [n for n in range(3) if abs(t - last - LENGTHS[n]) <= LENGTH_TOL + GRACE]
        if not size:
            w.fail("exchange %d: interval %d of %s lasts %d ticks, which is neither S nor M nor L" % (k, i, what, t - last))
        if size[0] == prev:
            w.fail("exchange %d: interval %d of %s has the same length as the one before" % (k, i, what))
        bits.append(0 if size[0] == (prev + 1) % 3 else 1)
        prev, last = size[0], t
    w.log["sent"].append((k, what, first, last))
    return bits, last


def say(w, k, bits):
    """Sends a message, starting with the next tick. Returns the tick of its last edge."""
    first = w.t + 1
    w.drive("LINE", 1)
    yield from w.sleep(w.span(HERALD - HERALD_TOL, HERALD, HERALD + HERALD_TOL))
    prev, level = 2, 0
    for b in bits:
        prev = (prev + (2 if b else 1)) % 3
        w.drive("LINE", level)
        level ^= 1
        n = LENGTHS[prev]
        yield from w.sleep(w.span(n - LENGTH_TOL, n, n + LENGTH_TOL))
    not_returned(w, k)
    w.drive("LINE", 0)
    last = w.t + 1
    yield from w.sleep(w.span(*RELEASE))
    w.release("LINE")
    w.log["heard"].append((first, last))
    return last


def compare(w, k, what, bits, fields, start):
    """fields: (name, bits, expected value). Returns the check of the message."""
    at = 0
    for name, n, want in fields:
        got = to_int(bits[at:at + n])
        at += n
        if got != want:
            w.fail("exchange %d: %s carries %s %d instead of %d" % (k, what, name, got, want))
    want, got = check_of(bits[:at], start), to_int(bits[at:])
    if got != want:
        w.fail("exchange %d: the check of %s is 0x%02X instead of 0x%02X" % (k, what, got, want))
    return want


def quiet(w, k, after):
    """Nothing may happen until the user asks for the next exchange."""
    while w.txn == k:
        name = yield from w.change(("LINE", "GATE", "*"))
        if name is not None and w.txn == k:
            w.fail("exchange %d: %s changes after %s, although the exchange is over" % (k, name, after))


def load(w, txns):
    turn = FIRST_TURN
    for k, txn in enumerate(txns):
        bid = w.log["bids"][k]
        yield from w.begun(k)
        first = yield from w.wait("LINE", 1, GIVE_UP + GRACE + 1)
        if first is None:
            w.fail("exchange %d: no ASK within %d ticks" % (k, GIVE_UP))
        bits, last = yield from hear(w, k, "ASK", first, 26)
        chain = compare(w, k, "ASK", bits, (("kind", 2, 0), ("slot", 4, txn["slot"]), ("ceiling", 8, txn["ceiling"]),
                                           ("turn", 4, turn)), START)
        if (yield from w.change("LINE", w.span(*ANSWER) - 1)) is not None:
            w.fail("exchange %d: LINE changes after the last edge of ASK" % k)

        if "heat" in bid:
            body = to_bits(2, 2) + to_bits(bid["heat"] & 255, 8)
            last = yield from say(w, k, body + to_bits(check_of(body, chain), 8))
            w.log["ends"].append(last)
            yield from quiet(w, k, "CONTENT")
            continue

        body = to_bits(1, 2) + to_bits(bid["most"], 8) + to_bits(bid["least"], 8) + to_bits(bid["soft"], 4)
        chain = check_of(body, chain)
        last = yield from say(w, k, body + to_bits(chain, 8))
        first = yield from w.edge("LINE", "rise", last + VERDICT_MAX + GRACE + 1 - w.t)
        if first is None or first - last > VERDICT_MAX + GRACE:
            w.fail("exchange %d: VERDICT misses its deadline of %d ticks after the last edge of WANT" % (k, VERDICT_MAX))
        if first - last < VERDICT_MIN - GRACE:
            w.fail("exchange %d: VERDICT begins %d ticks after the last edge of WANT, earlier than %d" % (
                k, first - last, VERDICT_MIN))
        bits, last = yield from hear(w, k, "VERDICT", first, 20)
        result, amount = settle(bid, txn["ceiling"])
        compare(w, k, "VERDICT", bits, (("kind", 2, 3), ("result", 2, result), ("amount", 8, amount)), chain)
        turn = (turn + 1) % 16
        if result == 2:
            w.log["ends"].append(last)
            yield from quiet(w, k, "a VERDICT that defers")
            continue

        name = yield from w.change(("LINE", "GATE"), GATE_MAX + GRACE + 1)
        if name == "LINE":
            w.fail("exchange %d: LINE changes after the last edge of VERDICT" % k)
        up = w.t
        if name is None or not GATE_MIN - GRACE <= up - last <= GATE_MAX + GRACE:
            w.fail("exchange %d: GATE does not rise %d to %d ticks after the last edge of VERDICT" % (k, GATE_MIN, GATE_MAX))
        not_returned(w, k)
        pulse = 240 + 40 * bid["soft"]
        # look once more just before the earliest allowed end of the pulse
        early = pulse - PULSE_TOL - GRACE - 2
        name = yield from w.change(("LINE", "GATE"), early)
        if name is None:
            not_returned(w, k)
            name = yield from w.change(("LINE", "GATE"), pulse + PULSE_TOL + GRACE + 1 - early)
        if name == "LINE":
            w.fail("exchange %d: LINE changes during the pulse on GATE" % k)
        if name is None or abs(w.t - up - pulse) > PULSE_TOL + GRACE:
            w.fail("exchange %d: the pulse on GATE lasts %s ticks instead of %d with a tolerance of %d" % (
                k, "too many" if name is None else w.t - up, pulse, PULSE_TOL))
        w.log["gates"] += [up, w.t]
        w.log["ends"].append(w.t)
        yield from quiet(w, k, "the pulse on GATE")


def peers(w, txns):
    cases = list(CASES)
    w.rng.shuffle(cases)
    w.log["bids"] = [make_bid(w.rng, c, t["ceiling"]) for c, t in zip(cases, txns)]
    w.log["sent"], w.log["heard"], w.log["gates"], w.log["ends"] = [], [], [], []
    return [load(w, txns)]


# ---- afterwards ----
def check(w, txns, replies):
    log = w.log
    for name in WIRES:
        if w.trace[name][0][1] != 0:
            w.fail("before exchange 0: %s is not at its idle level 0 after setup" % name)

    asks = [s for s in log["sent"] if s[1] == "ASK"]
    k = len(log["ends"])
    if k < len(txns):
        if len(asks) <= k:
            w.fail("exchange %d: no ASK was sent" % k)
        w.fail("exchange %d: it was not finished on the wires" % k)

    def near(tick):
        return max([s[0] for s in asks if s[2] <= tick], default=0)

    messages = [(s[2], s[3]) for s in log["sent"]] + log["heard"]
    for t, _ in w.edges("LINE"):
        if not any(a <= t <= b for a, b in messages):
            w.fail("exchange %d: LINE has an extra edge outside all messages" % near(t))
    for t, _ in w.edges("GATE"):
        if t not in log["gates"]:
            w.fail("exchange %d: GATE has an edge where none is allowed" % near(t))

    for k in range(1, len(txns)):
        gap = asks[k][2] - log["ends"][k - 1]
        if gap < PAUSE - GRACE:
            w.fail("exchange %d: ASK begins %d ticks after the end of the exchange before, the pause is at least %d" % (
                k, gap, PAUSE))

    # when the device drove LINE
    periods, since = [], None
    for t, v in w.drives["LINE"]:
        if v is not None and since is None:
            since = t
        elif v is None and since is not None:
            periods.append((since, t))
            since = None
    if since is not None:
        periods.append((since, 1 << 60))
    for k, what, first, last in log["sent"]:
        mine = [p for p in periods if p[0] <= first < p[1]]
        if not mine or mine[0][1] < last:
            w.fail("exchange %d: the device does not drive LINE throughout %s" % (k, what))
        a, b = mine[0]
        if first - a > EARLY_DRIVE + GRACE:
            w.fail("exchange %d: the device drives LINE more than %d ticks before %s" % (k, EARLY_DRIVE, what))
        if not RELEASE[0] - GRACE <= b - last <= RELEASE[2] + GRACE:
            w.fail("exchange %d: the device does not release LINE %d to %d ticks after the last edge of %s" % (
                k, RELEASE[0], RELEASE[2], what))
        periods.remove(mine[0])
    if periods:
        w.fail("exchange %d: the device drives LINE while it has no message to send" % near(periods[0][0]))

    if len(replies) != len(txns):
        w.fail("exchange %d: transact returned nothing" % len(replies))
    for k, txn in enumerate(txns):
        bid = log["bids"][k]
        if "heat" in bid:
            want = {"outcome": "content", "heat": bid["heat"]}
        else:
            result, amount = settle(bid, txn["ceiling"])
            want = dict(bid, outcome=OUTCOMES[result], amount=amount)
        if replies[k] != want:
            w.fail("exchange %d: transact returned %r instead of %r" % (k, replies[k], want))
