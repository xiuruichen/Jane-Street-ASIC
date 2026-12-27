"""Test for OSTLER, the power lease link. This file plays the shelf."""

WIRES = {"BEAT": "out", "LEFT": "od", "RIGHT": "od"}
IDLE = {}
READY = None
MAX_TICKS = 1_200_000
TAIL = 3000

G = 2                       # grace on every limit
GIVE_UP = 100_000           # ten such waits and ten slowest exchanges fit into MAX_TICKS; an eleventh would not
LANES = ("LEFT", "RIGHT")
LEASE, RETURN, OFFER, RECEIPT, SHUT = 1, 2, 4, 5, 6
VERDICTS = {"TAKE": 1, "LEAVE": 2, "AGAIN": 4}
FIELDS = ("kind digit", "port digit", "watts digit 1", "watts digit 2", "watts digit 3",
          "ticket digit 1", "ticket digit 2", "check digit 1", "check digit 2")

# (what happens to the bids before one is accepted, damage of the answers before a good one, good answer)
LEASE_SCRIPTS = [
    ((), (), "exact"),
    ((), (), "short"),
    (("silence", "refuse"), ("sum", "hole"), "enough"),
    (("silence", "refuse", "refuse"), (), None),
    ((), ("sum", "fence", "port"), None),
    ((), ("stray",), "shut"),
]
RETURN_SCRIPTS = [
    ((), (), "receipt"),
    (("refuse",), ("hole", "port"), "shut"),
    ((), ("sum", "fence", "port"), None),
    (("refuse", "refuse", "silence"), (), None),
]


def octal(value, n):
    return [(value >> (3 * i)) & 7 for i in reversed(range(n))]


def with_check(digits, start):
    s = (start + sum((2 * i + 1) * d for i, d in enumerate(digits))) % 64
    return digits + octal(63 - s, 2)


def to_symbols(digits):
    out = []
    for d in digits:
        out += [(d + 1) // 3, (d + 1) % 3]
    return out


def transactions(rng):
    ops = ["lease"] * len(LEASE_SCRIPTS) + ["return"] * len(RETURN_SCRIPTS)
    rng.shuffle(ops)
    out = []
    for op in ops:
        if op == "lease":
            watts = rng.randint(64, 511)
            out.append({"op": op, "port": rng.randint(0, 7), "watts": watts,
                        "floor": rng.randint(20, watts), "ticket": 0})
        else:
            out.append({"op": op, "port": rng.randint(0, 7), "watts": rng.randint(1, 511),
                        "floor": 0, "ticket": rng.randint(1, 63)})
    return out


def answer_symbols(rng, kind, port, amount, ticket, hurt):
    if hurt == "port":
        port = (port + rng.randint(1, 7)) % 8
    digits = with_check([kind, port] + octal(amount, 3) + octal(ticket, 2), 42)
    if hurt == "sum":
        i = rng.randrange(9)
        digits[i] = (digits[i] + rng.randint(1, 7)) % 8
    symbols = [0, 0] + to_symbols(digits)
    if hurt == "fence":
        symbols[1] = rng.choice((1, 2))
    elif hurt == "stray":
        i = 2 + 2 * rng.randrange(9)
        symbols[i:i + 2] = [0, 0]
    elif hurt == "hole":
        symbols[rng.randrange(1, 20)] = None
    return symbols


def put(w, symbol):
    """0: LEFT low, 1: RIGHT low, 2: both low, None: both released."""
    for lane, users in (("LEFT", (0, 2)), ("RIGHT", (1, 2))):
        if symbol in users:
            w.drive(lane, 0)
        else:
            w.release(lane)


def pulls(w, t0, t1):
    """Tick at which the device first pulled a lane in t0 <= tick < t1, or None."""
    return min((t for lane in LANES for t, v in w.drives[lane] if v == 0 and t0 <= t < t1), default=None)


def held(w):
    return any(w.dev[lane] is not None for lane in LANES)


def quiet(w, until, text):
    while True:
        if w.level("BEAT") or held(w):
            w.fail(text)
        if w.t >= until:
            return
        yield from w.change(("BEAT",) + LANES, until - w.t)


def first_bid_rise(w, k):
    end = w.t + GIVE_UP + G
    while True:
        if w.txn > k:
            w.fail("exchange %d: no bid was sent" % (k + 1))
        if w.level("BEAT"):
            return w.t
        if w.t >= end:
            w.fail("exchange %d: no bid was sent within %d ticks" % (k + 1, GIVE_UP))
        yield from w.change(("BEAT", "*"), end - w.t)


def high_time(w, name, i, r, k=None):
    """Waits for the fall of BEAT. With k, also checks that transact had not returned for exchange k before it."""
    returned = None
    if k is None:
        f = yield from w.edge("BEAT", "fall", 60 + G + 1)
    else:
        while w.level("BEAT") and w.t <= r + 60 + G:
            if returned is None and w.done >= k:
                returned = w.t
            yield from w.sleep(1)
        f = None if w.level("BEAT") else w.t
    if f is None or f - r > 60 + G:
        w.fail("%s: BEAT stayed high longer than 60 ticks at beat %d" % (name, i + 1))
    if f - r < 30 - G:
        w.fail("%s: BEAT was high for only %d ticks at beat %d, the minimum is 30" % (name, f - r, i + 1))
    if returned is not None and returned <= f - G:
        w.fail("%s: transact returned before the exchange was over" % name)
    return f


def low_time(w, name, i, f):
    r = w.t if w.level("BEAT") else (yield from w.edge("BEAT", "rise", max(1, f + 60 + G + 1 - w.t)))
    if r is None or r - f > 60 + G:
        w.fail("%s: BEAT stayed low longer than 60 ticks before beat %d" % (name, i + 1))
    if r - f < 30 - G:
        w.fail("%s: BEAT was low for only %d ticks before beat %d, the minimum is 30" % (name, r - f, i + 1))
    return r


def take(w, name, n, r, mark, k):
    """Receives n beats of a message of the device; the first rise was at r. Returns (digit values, last fall)."""
    first = pulls(w, mark, r + 1)
    if first is not None and r - first > 100 + G:
        w.fail("%s: a lane was pulled low %d ticks before the first rise of BEAT, the maximum is 100"
               % (name, r - first))
    symbols, f = [], None
    for i in range(n):
        if i:
            r = yield from low_time(w, name, i, f)
        left, right = w.level("LEFT"), w.level("RIGHT")
        if left and right:
            w.fail("%s: no lane is low at beat %d" % (name, i + 1))
        symbols.append(2 if not left and not right else 0 if not left else 1)
        f = yield from high_time(w, name, i, r, k if i == n - 1 else None)
        for lane in LANES:
            if w.edges(lane, r - 10 + G + 1, r + 20 - G):
                w.fail("%s: %s changed near the rise of beat %d, it must be stable from 10 ticks before to "
                       "20 ticks after it" % (name, lane, i + 1))
    yield from w.until(f + 30 + G + 1)
    if w.edges("BEAT", f + 1):
        w.fail("%s: BEAT went on after the last of %d beats" % (name, n))
    if held(w):
        w.fail("%s: the lanes were not released within 30 ticks after the last fall of BEAT" % name)
    return [3 * a + b - 1 for a, b in zip(symbols[::2], symbols[1::2])], f


def give(w, name, symbols, base, k):
    """Sends an answer. Returns (tick of the nod, last fall)."""
    yield from quiet(w, base + w.span(60, 250, 600) - 1,
                     "%s: the device did something on the wires while it had to wait for the shelf" % name)
    put(w, symbols[0])
    nod = w.t + 1
    r = yield from w.edge("BEAT", "rise", 300 + G + 2)
    if r is None or r - nod > 300 + G:
        w.fail("%s: BEAT did not rise within 300 ticks after the nod" % name)
    if r - nod < 60 - G:
        w.fail("%s: BEAT rose %d ticks after the nod, the minimum is 60" % (name, r - nod))
    f = None
    for i in range(len(symbols)):
        if i:
            r = yield from low_time(w, name, i, f)
        f = yield from high_time(w, name, i, r, k if i == len(symbols) - 1 else None)
        yield from w.until(f + w.span(4, 10, 20) - 1)
        put(w, symbols[i + 1] if i + 1 < len(symbols) else None)
    return nod, f


def later_rise(w, name, base, lo, hi, since):
    r = w.t if w.level("BEAT") else (yield from w.edge("BEAT", "rise", max(1, base + hi + G + 1 - w.t)))
    if r is None or r - base > hi + G:
        w.fail("%s: BEAT did not rise within %d ticks after %s" % (name, hi, since))
    if r - base < lo - G:
        w.fail("%s: BEAT rose %d ticks after %s, the minimum is %d" % (name, r - base, since, lo))
    return r


def result(status, bids, agains, amount=None, ticket=None):
    return {"status": status, "amount": amount, "ticket": ticket, "bids": bids, "agains": agains}


def check_bid(w, name, digits, want):
    if digits[0] != -1:
        w.fail("%s: the first pair of symbols is not the fence" % name)
    for field, got, right in zip(FIELDS, digits[1:], want):
        if got != right:
            w.fail("%s: %s is %s, expected %d" % (name, field, "a fence" if got < 0 else got, right))


def one_exchange(w, k, txn, script, over, mark):
    """Returns (expected result, tick at which the exchange was over, mark, text for anything that follows)."""
    ex = "exchange %d" % (k + 1)
    troubles, hurts, good = script
    lease = txn["op"] == "lease"
    want = with_check([LEASE if lease else RETURN, txn["port"]] + octal(txn["watts"], 3) + octal(txn["ticket"], 2), 21)

    # ---- bids ----
    base = lo = hi = since = None
    bids = 0
    while True:
        bids += 1
        name = "%s, bid %d" % (ex, bids)
        if bids == 1:
            r = yield from first_bid_rise(w, k)
            if over is not None and r - over < 200 - G:
                w.fail("%s: BEAT rose %d ticks after the end of the exchange before, the minimum is 200"
                       % (name, r - over))
        else:
            r = yield from later_rise(w, name, base, lo, hi, since)
        digits, f = yield from take(w, name, 20, r, mark, k)
        check_bid(w, name, digits, want)
        mark = f + 1
        if bids > len(troubles):
            break
        last = bids == 3
        if troubles[bids - 1] == "refuse":
            yield from quiet(w, f + w.span(60, 250, 600) - 1,
                             "%s: the device did something on the wires while it had to wait for the shelf" % name)
            w.drive("RIGHT", 0)
            yield from quiet(w, w.t + w.span(80, 120, 160),
                             "%s: the device did something on the wires during the refusal" % name)
            w.release("RIGHT")
            base, lo, hi, since = w.t + 1, 200, 500, "the end of the refusal"
            status = "refused"
        else:
            base, lo, hi, since = f, 800, 1100, "the last fall of the bid without reply"
            status = "silent"
            if last:
                yield from quiet(w, f + 800 - G, "%s: only 3 bids are allowed, but something followed" % name)
                base = f + 800
        if last:
            if w.done >= k:
                w.fail("%s: transact returned before the exchange was over" % ex)
            return result(status, 3, 0), base, mark, "%s: only 3 bids are allowed, but something followed" % ex

    # ---- answers ----
    rng, port = w.rng, txn["port"]
    if good == "shut":
        kind, amount, ticket = SHUT, rng.randint(1, 511), 0
    elif not lease:
        kind, amount, ticket = RECEIPT, rng.randint(0, 511), txn["ticket"]
    else:
        lowest, highest = {"exact": (txn["floor"],) * 2,
                           "short": (txn["floor"] - 1,) * 2}.get(good, (txn["floor"], txn["watts"]))
        kind, amount, ticket = OFFER, rng.randint(lowest, highest), rng.randint(1, 63)
    base = f
    for i in range(3):
        name = "%s, answer %d" % (ex, i + 1)
        hurt = hurts[i] if i < len(hurts) else None
        nod, f = yield from give(w, name, answer_symbols(rng, kind, port, amount, ticket, hurt), base, k)
        if hurt:
            verdict = "AGAIN" if i < 2 else "LEAVE"
            reply = result("garbled", bids, 2)
        elif kind == OFFER:
            verdict = "TAKE" if amount >= txn["floor"] else "LEAVE"
            reply = result("taken" if verdict == "TAKE" else "left", bids, i, amount, ticket)
        else:
            return (result("returned" if kind == RECEIPT else "shut", bids, i, amount, ticket), f, nod,
                    "%s: a good RECEIPT or SHUT must not be answered, but something followed" % ex)
        name = "%s, verdict %d" % (ex, i + 1)
        r = yield from later_rise(w, name, f, 60, 150, "the last fall of the answer")
        first = pulls(w, nod, r + 1)
        if first is not None and first < f + 24 - G:
            w.fail("%s: the device pulled a lane low earlier than 24 ticks after the last fall of the answer" % name)
        digits, f = yield from take(w, name, 4, r, nod, k)
        code = VERDICTS[verdict]
        if digits != [code, 7 - code]:
            got = [n for n, c in VERDICTS.items() if digits == [c, 7 - c]]
            w.fail("%s: got %s, expected %s" % (name, got[0] if got else "the digits %s" % digits, verdict))
        base = f
        if verdict != "AGAIN":
            return reply, f, f + 1, "%s: something followed on the wires after the last verdict" % ex


def shelf(w, txns):
    if w.level("BEAT") or held(w):
        w.fail("after the setup BEAT must be low and the lanes released")
    leases, returns = list(LEASE_SCRIPTS), list(RETURN_SCRIPTS)
    w.rng.shuffle(leases)
    w.rng.shuffle(returns)
    w.log["expected"] = []
    over, mark = None, 0
    for k, txn in enumerate(txns):
        trouble, hurts, good = (leases if txn["op"] == "lease" else returns).pop()
        hurts = list(hurts)
        w.rng.shuffle(hurts)
        while w.txn < k:                                # begun(k) without a READY wire
            yield from w.begun(k)
        reply, over, mark, text = yield from one_exchange(w, k, txn, (trouble, hurts, good), over, mark)
        w.log["expected"].append(reply)
        while w.txn <= k:
            if w.level("BEAT") or held(w) or pulls(w, mark, w.t + 1) is not None:
                w.fail(text)
            yield from w.change(("*", "BEAT") + LANES)


def peers(w, txns):
    return [shelf(w, txns)]


def check(w, txns, replies):
    expected = w.log.get("expected", [])
    if len(expected) < len(txns):
        k = len(expected)
        w.fail("exchange %d: no bid was sent, or the exchange was not finished on the wires" % (k + 1))
    if len(replies) != len(txns):
        w.fail("%d results were returned for %d exchanges" % (len(replies), len(txns)))
    for k, (got, want) in enumerate(zip(replies, expected)):
        if not isinstance(got, dict) or set(got) != set(want):
            w.fail("exchange %d: transact returned %r, expected a dict with the keys %s"
                   % (k + 1, got, ", ".join(want)))
        for key, right in want.items():
            if type(got[key]) is not type(right) or got[key] != right:
                w.fail("exchange %d: transact returned %r for %s, expected %r" % (k + 1, got[key], key, right))
