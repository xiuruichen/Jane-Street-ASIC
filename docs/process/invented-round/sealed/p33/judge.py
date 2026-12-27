"""Test for a TURNSTILE pod. The peer plays the dispenser ("host"); the device under test is the pod."""
from wires import Fail  # noqa: F401  (part of the interface)

WIRES = {"STEP": "in", "TOOK": "out", "DA": "od", "DB": "od", "RDY": "out"}
IDLE = {"STEP": 0}
READY = "RDY"
MAX_TICKS = 1_000_000
TAIL = 3000

GRACE = 2
POLY, START = 0x4B7, 0x9D2
EVERYONE = 15
GAUGE, DOSE, HOLD, FREE = 0x3, 0x5, 0xA, 0xC
LEVEL, GRANT, DENY = 0x6, 0x9, 0xE
KIND_NAME = {LEVEL: "LEVEL", GRANT: "GRANT", DENY: "DENY"}
LAYOUT = {LEVEL: (("stock", 16), ("temp", 8)), GRANT: (("left", 16),), DENY: (("cause", 4),)}

A, B, C, OPEN = 0, 1, 2, 3
PULLS = {A: (0, 1), B: (1, 0), C: (0, 0), OPEN: (1, 1)}      # levels of (DA, DB)
SYMBOL = {v: k for k, v in PULLS.items()}

TOOK_MAX = 120
SETTLE = 12
REPLY_MIN, REPLY_MAX = 30, 140
RDY_MAX = 400
SILENCE = 400


# ---------------------------------------------------------------- coding
def lsb_first(value, width):
    return [(value >> i) & 1 for i in range(width)]


def number(bits):
    return sum(b << i for i, b in enumerate(bits))


def check_value(bits, start):
    reg = start
    for b in bits:
        turn = (reg >> 11) ^ b
        reg = (reg << 1) & 0xFFF
        if turn:
            reg ^= POLY
    return reg


def check_bits(value):
    return [(value >> i) & 1 for i in range(11, -1, -1)]


def to_symbols(bits):
    out, s = [], C
    for b in bits:
        s = (s + (1 if b else 2)) % 3
        out.append(s)
    return out


def request_body(pod, verb, *fields):
    bits = lsb_first(pod, 4) + lsb_first(verb, 4)
    for value, width in fields:
        bits += lsb_first(value, width)
    return bits


# the worked example of the sheet
assert check_value(request_body(6, GAUGE), START) == 0xB45, "sheet example: request check"
assert check_value(lsb_first(LEVEL, 4) + lsb_first(5000, 16) + lsb_first(0xF9, 8), 0xB45) == 0x0A2, \
    "sheet example: reply check"


# ---------------------------------------------------------------- what is exchanged
def transactions(rng):
    pod = rng.randint(0, 14)
    return [{"pod": pod,
             "stock": rng.randint(1000, 60000),
             "temp": rng.randint(0, 127) if k % 4 == 0 else rng.randint(-128, -1),
             "top_speed": rng.randint(20, 200)} for k in range(12)]


def plan(rng, txns):
    """One dict per exchange: symbols to send, the expected reply fields (or None) and the expected return value."""
    # the good GAUGE and the DOSE "held" come while the flag is set
    units = [["hold", "stall", "gauge", "held", "free", "exact"], ["flip", "grant"],
             ["cut", "short"], ["foreign", "fast"]]
    rng.shuffle(units)
    cases = [c for u in units for c in u]
    out = []
    for case, txn in zip(cases, txns):
        pod, stock, top = txn["pod"], txn["stock"], txn["top_speed"]
        volume, speed = rng.randint(1, stock - 1), rng.randint(1, top)
        reply, back = None, {"event": "damaged"}
        if case in ("gauge", "stall"):
            body = request_body(pod, GAUGE)
            if case == "gauge":
                reply = (LEVEL, {"stock": stock, "temp": txn["temp"] & 0xFF})
                back = {"event": "gauge"}
        elif case in ("hold", "flip"):
            reason = rng.randint(0, 255)
            body = request_body(EVERYONE, HOLD, (reason, 8))
            if case == "hold":
                back = {"event": "hold", "reason": reason}
        elif case == "free":
            body = request_body(EVERYONE, FREE)
            back = {"event": "free"}
        else:
            to = pod
            if case == "foreign":
                to = rng.choice([p for p in range(15) if p != pod])
                back = {"event": "foreign"}
            elif case == "exact":
                volume, speed = stock, top
            elif case == "short":
                volume, speed = stock + 1, top
            elif case in ("fast", "held"):          # all later causes fit too: the first one must win
                volume, speed = rng.randint(stock + 1, 65535), rng.randint(top + 1, 255)
            body = request_body(to, DOSE, (volume, 16), (speed, 8))
            if case in ("grant", "exact"):
                reply = (GRANT, {"left": stock - volume})
                back = {"event": "grant", "volume": volume, "speed": speed}
            elif case in ("held", "fast", "short"):
                cause = {"held": 1, "fast": 2, "short": 3}[case]
                reply = (DENY, {"cause": cause})
                back = {"event": "deny", "cause": cause, "volume": volume, "speed": speed}
        check = check_value(body, START)
        bits = body + check_bits(check)
        if case == "flip":
            bits[rng.randrange(len(bits))] ^= 1
        symbols = to_symbols(bits)
        if case == "cut":
            symbols = symbols[:-rng.randint(1, 8)]
        if case == "stall":
            at = rng.randrange(1, len(symbols))
            symbols.insert(at, symbols[at - 1])
        out.append({"case": case, "symbols": symbols, "check": check, "reply": reply, "back": back})
    return out


WHY = {"hold": "a message to everyone", "free": "a message to everyone", "flip": "a request with a wrong check value",
       "stall": "a request with a repeated symbol", "cut": "a request that was cut short",
       "foreign": "a request for another pod"}


# ---------------------------------------------------------------- the host
def put(w, symbol):
    for name, level in zip(("DA", "DB"), PULLS[symbol]):
        if level:
            w.release(name)
        else:
            w.drive(name, 0)


def step_up(w, k):
    """Raise STEP and wait for TOOK. Returns the tick at which TOOK rose."""
    if w.level("TOOK"):
        w.fail("exchange %d: TOOK is high although no step is requested" % k)
    w.drive("STEP", 1)
    s = w.t + 1
    r = yield from w.wait("TOOK", 1, 3000)
    if r is None:
        w.fail("exchange %d: TOOK did not rise after STEP rose" % k)
    if r - s > TOOK_MAX + GRACE:
        w.fail("exchange %d: TOOK rose %d ticks after STEP rose, at most %d are allowed" % (k, r - s, TOOK_MAX))
    w.log["took"].append(r)
    return r


def step_down(w, k):
    """Drop STEP some time after TOOK rose. Returns the tick of the edge."""
    yield from w.sleep(w.span(20, 30, 60) - 1)
    if not w.level("TOOK"):
        w.fail("exchange %d: TOOK fell before STEP fell" % k)
    w.drive("STEP", 0)
    return w.t + 1


def took_down(w, k, f):
    c = yield from w.wait("TOOK", 0, 3000)
    if c is None:
        w.fail("exchange %d: TOOK did not fall after STEP fell" % k)
    fell(w, k, f, c)
    return c


def fell(w, k, f, c):
    if c - f > TOOK_MAX + GRACE:
        w.fail("exchange %d: TOOK fell %d ticks after STEP fell, at most %d are allowed" % (k, c - f, TOOK_MAX))
    w.log["took"].append(c)


def send(w, k, symbols):
    """Send a request. Returns the tick of the last falling edge of STEP."""
    put(w, C)
    opened = w.t + 1
    w.log["opened"].append(opened)
    yield from w.sleep(w.span(60, 90, 140))
    f = None
    for symbol in symbols + [OPEN]:
        put(w, symbol)
        yield from w.sleep(w.span(20, 30, 60))
        yield from step_up(w, k)
        f = yield from step_down(w, k)
        if symbol != OPEN:
            yield from took_down(w, k, f)
            yield from w.sleep(w.span(10, 20, 40) - 1)
    falls = [t for t, v in w.edges("RDY", opened) if v == 0]
    if not falls or falls[0] - opened > RDY_MAX + GRACE:
        w.fail("exchange %d: RDY did not go low within %d ticks after the request was opened" % (k, RDY_MAX))
    return f


def await_reply(w, k, f, item):
    """Watch TOOK, DA and DB after the request. Returns the tick at which the device first pulled, or None."""
    wanted = item["reply"] is not None
    if not (w.level("DA") and w.level("DB")):
        w.fail("exchange %d: the device pulls DA or DB before the request is over" % k)
    end = f + (2000 if wanted else SILENCE)
    took = first = both = None
    while w.t < end:
        got = yield from w.change(("TOOK", "DA", "DB"), end - w.t)
        if got is None:
            break
        da, db = w.level("DA"), w.level("DB")
        if took is None and not w.level("TOOK"):
            took = w.t
            fell(w, k, f, took)
        if first is None and not (da and db):
            first = w.t
            if not wanted:
                w.fail("exchange %d: the device must stay silent after %s, but it pulled DA or DB low"
                       % (k, WHY[item["case"]]))
            if first - f < REPLY_MIN - GRACE:
                w.fail("exchange %d: the reply was opened %d ticks after the request, at least %d are required"
                       % (k, first - f, REPLY_MIN))
        if both is None and not da and not db:
            both = w.t
            if both - f > REPLY_MAX + GRACE:
                w.fail("exchange %d: the reply was opened after the deadline: %d ticks after the request, at most %d "
                       "are allowed" % (k, both - f, REPLY_MAX))
        if wanted and took is not None and both is not None:
            return first
    if took is None:
        w.fail("exchange %d: TOOK did not fall after the last step of the request" % k)
    if wanted:
        w.fail("exchange %d: no reply to a good request (DA and DB were not both pulled low)" % k)
    w.log["over"].append(took)
    return None


def receive(w, k, first, item):
    """Fetch the reply step by step and compare it."""
    opened = w.t
    yield from w.sleep(w.span(40, 60, 100) - 1)
    for name in ("DA", "DB"):
        if w.level(name) or w.edges(name, opened + 1):
            w.fail("exchange %d: %s was let go before the first step of the reply was requested" % (k, name))
    bits, last = [], C
    while True:
        r = yield from step_up(w, k)
        symbol = SYMBOL[(w.level("DA"), w.level("DB"))]
        f = yield from step_down(w, k)
        for name in ("DA", "DB"):
            if w.edges(name, r - SETTLE + GRACE + 1, f):
                w.fail("exchange %d: reply step %d: %s was not settled from %d ticks before TOOK rose until STEP fell"
                       % (k, len(bits), name, SETTLE))
        c = yield from took_down(w, k, f)
        if symbol == OPEN:
            w.log["windows"].append((first, r))
            w.log["over"].append(c)
            break
        if symbol == last:
            w.fail("exchange %d: reply step %d repeats the symbol before it" % (k, len(bits)))
        bits.append(1 if (symbol - last) % 3 == 1 else 0)
        last = symbol
        if len(bits) > 60:
            w.fail("exchange %d: the reply does not end with an open step" % k)
        yield from w.sleep(w.span(30, 50, 100) - 1)

    kind, fields = item["reply"]
    if len(bits) < 4 or number(bits[:4]) != kind:
        got = "0x%X" % number(bits[:4]) if len(bits) >= 4 else "missing"
        w.fail("exchange %d: the kind of the reply is %s, but it must be %s (0x%X)" % (k, got, KIND_NAME[kind], kind))
    length = 4 + sum(width for _, width in LAYOUT[kind]) + 12
    if len(bits) != length:
        w.fail("exchange %d: the %s reply has %d bits instead of %d" % (k, KIND_NAME[kind], len(bits), length))
    if bits[-12:] != check_bits(check_value(bits[:-12], item["check"])):
        w.fail("exchange %d: the check value of the reply is wrong" % k)
    at = 4
    for name, width in LAYOUT[kind]:
        value = number(bits[at:at + width])
        at += width
        if value != fields[name]:
            w.fail("exchange %d: field %s of the %s reply is 0x%X, but it must be 0x%X"
                   % (k, name, KIND_NAME[kind], value, fields[name]))


def host(w, txns):
    for k in range(len(txns)):
        item = w.log["plan"][k]
        yield from w.begun(k)
        yield from w.sleep(w.span(100, 200, 400))
        if not w.level("RDY"):
            w.fail("exchange %d: RDY went low before the request was opened" % k)
        if not (w.level("DA") and w.level("DB")):
            w.fail("exchange %d: the device pulls DA or DB before the request" % k)
        f = yield from send(w, k, item["symbols"])
        first = yield from await_reply(w, k, f, item)
        if first is not None:
            yield from receive(w, k, first, item)
        w.log["finished"] = k + 1


def clerk(w, count):
    """Notes when transact was called for each exchange."""
    for k in range(count):
        while w.txn < k:
            yield ("c", ("*",), None)
        w.log["called"].append(w.t)


def peers(w, txns):
    w.log.update(plan=plan(w.rng, txns), opened=[], over=[], windows=[], took=[], called=[], finished=0)
    return [clerk(w, len(txns)), host(w, txns)]


# ---------------------------------------------------------------- after the run
def check(w, txns, replies):
    log, n = w.log, len(txns)
    if log["finished"] < n:
        k = log["finished"]
        if len(log["opened"]) <= k:
            w.fail("exchange %d never took place: RDY did not go high for it" % k)
        w.fail("exchange %d was never completed: transact returned too early" % k)

    # RDY: one rise and one fall for each exchange
    if w.trace["RDY"][0][1]:
        w.fail("exchange 0: RDY was high before transact was called")
    ready = w.edges("RDY")
    for k in range(n):
        if len(ready) < 2 * k + 2:
            w.fail("exchange %d: RDY did not go high and low once" % k)
        rise, fall = ready[2 * k][0], ready[2 * k + 1][0]
        if rise < log["called"][k] - GRACE:
            w.fail("exchange %d: RDY went high before transact was called" % k)
        if k and rise < log["over"][k - 1] - GRACE:
            w.fail("exchange %d: RDY went high before exchange %d was over" % (k, k - 1))
        if not 0 <= fall - log["opened"][k] <= RDY_MAX + GRACE:
            w.fail("exchange %d: RDY must go low 0 to %d ticks after the request was opened" % (k, RDY_MAX))
    if len(ready) > 2 * n:
        w.fail("exchange %d: RDY changed again after the last exchange" % (n - 1))

    # TOOK: only the edges that answer STEP
    if w.trace["TOOK"][0][1]:
        w.fail("exchange 0: TOOK was high before the first request")
    seen = [t for t, _ in w.edges("TOOK")]
    if seen != log["took"]:
        extra = sorted(set(seen) - set(log["took"]))
        at = extra[0] if extra else 0
        k = max([i for i, t in enumerate(log["opened"]) if t <= at], default=0)
        w.fail("exchange %d: TOOK has an extra edge that no edge of STEP asked for" % k)

    # DA and DB: pulled by the device only inside its replies
    for name in ("DA", "DB"):
        d = w.drives[name]
        for i, (t, level) in enumerate(d):
            if level != 0:
                continue
            end = d[i + 1][0] if i + 1 < len(d) else w.t + 1
            if not any(a <= t and end <= b for a, b in log["windows"]):
                k = max([i for i, o in enumerate(log["opened"]) if o <= t], default=0)
                w.fail("exchange %d: the device pulled %s low outside a reply" % (k, name))

    # what the user got
    if len(replies) != n:
        w.fail("exchange %d: transact did not return" % len(replies))
    for k in range(n):
        want = log["plan"][k]["back"]
        if replies[k] != want:
            w.fail("exchange %d: transact returned %r, but it must return %r" % (k, replies[k], want))
