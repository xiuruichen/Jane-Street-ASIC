"""Judge for the Triptych head link. It plays the controller."""

ASK = ("ASK0", "ASK1", "ASK2")
SAY = ("SAY0", "SAY1", "SAY2")

WIRES = {"ASK0": "in", "ASK1": "in", "ASK2": "in",
         "SAY0": "out", "SAY1": "out", "SAY2": "out", "RDY": "out"}
IDLE = {"ASK0": 0, "ASK1": 0, "ASK2": 0}
READY = "RDY"
MAX_TICKS = 1_200_000
TAIL = 3000

GRACE = 2
COUNT = 12
OPEN, JOIN, CLOSE = 1, 2, 4
DIGIT = (3, 6, 5, 7)            # flip pattern of the digits 0..3
ALL = 15
LOOK, MOVE, STORE, FETCH, HALT, REFUSE = 1, 2, 3, 4, 5, 14
SEED = (0x5A, 0xC3)


# ---------------------------------------------------------------- coding
def walk(pq, data):
    p, q = pq
    for b in data:
        p ^= b
        p = (p << 3 | p >> 5) & 255
        q = (q + p) & 255
        q = (q << 1 | q >> 7) & 255
    return p, q


def flips(data):
    return [DIGIT[b >> s & 3] for b in data for s in (0, 2, 4, 6)]


def encode(head, kind, tag, data):
    """Returns the symbols of a request and the end values of its check."""
    top = [kind << 4 | head, len(data) << 4 | tag]
    pq = walk(SEED, top + data)
    return [OPEN] + flips(top) + [JOIN] + flips(data) + [JOIN] + flips(pq) + [CLOSE], pq


def to_bytes(part):
    d = [DIGIT.index(m) for m in part]
    return [d[i] | d[i + 1] << 2 | d[i + 2] << 4 | d[i + 3] << 6 for i in range(0, len(d), 4)]


# ---------------------------------------------------------------- what a right device does
def serve(txn, note, kind, data):
    """Returns (reason of refusal or 0, payload of the reply); changes the notebook."""
    n = len(data)
    sizes = {LOOK: (0, 0), MOVE: (3, 3), STORE: (2, 9), FETCH: (2, 2), HALT: (0, 0)}
    if kind not in sizes or not sizes[kind][0] <= n <= sizes[kind][1]:
        return 1, [1]
    pos = txn["position"]
    if kind == LOOK:
        return 0, [pos & 255, pos >> 8, txn["temperature"] & 255, txn["flags"]]
    if kind == HALT:
        return 0, [pos & 255, pos >> 8]
    if kind == MOVE:
        target = data[0] | data[1] << 8
        if not txn["low"] <= target <= txn["high"]:
            return 2, [2]
        far = abs(target - pos)
        return 0, [far & 255, far >> 8]
    if kind == STORE:
        at, new = data[0], data[1:]
        if at + len(new) > 16:
            return 3, [3]
        old = note[at]
        note[at:at + len(new)] = new
        return 0, [old]
    at, size = data
    if not 1 <= size <= 8 or at + size > 16:
        return 3, [3]
    return 0, note[at:at + size]


def transactions(rng):
    out = []
    for _ in range(COUNT):
        out.append({"head": rng.randint(0, 14),
                    "position": rng.randint(0, 65535),
                    "temperature": rng.randint(-128, 127),
                    "flags": rng.randint(0, 255),
                    "low": rng.randint(1, 30000),
                    "high": rng.randint(35000, 65534)})
    return out


# ---------------------------------------------------------------- wires
def send(w, symbols):
    """Sends symbols from now on. Returns (tick of the first edge, tick of the last edge)."""
    t = w.t
    first = t + 1
    for i, m in enumerate(symbols):
        if i:
            t += w.span(50, 60, 75)
        wires = [j for j in range(3) if m >> j & 1]
        w.rng.shuffle(wires)
        plan = sorted((w.span(0, 2, 4) if n else 0, j) for n, j in enumerate(wires))
        for off, j in plan:
            yield from w.until(t + off)
            w.log["ask"] ^= 1 << j
            w.drive(ASK[j], w.log["ask"] >> j & 1)
    return first, w.t + 1


def quiet(w, end, text):
    """No edge on the reply wires until tick ``end``."""
    while w.t < end:
        if (yield from w.change(SAY, end - w.t)) is not None:
            w.fail(text)


def say_state(w):
    return sum(w.level(n) << j for j, n in enumerate(SAY))


def listen(w, k, last):
    """Receives the symbols of the reply to a request whose CLOSE was at tick ``last``."""
    got = yield from w.change(SAY, last + 150 + GRACE - w.t)
    if got is None:
        w.fail("exchange %d: no reply began before the deadline of 150 ticks after CLOSE of a good request" % k)
    if w.t < last + 40 - GRACE:
        w.fail("exchange %d: the reply began %d ticks after CLOSE of the request, but at least 40 are required"
               % (k, w.t - last))
    first, symbols = w.t, []
    while True:
        t0 = w.t
        yield from w.sleep(6 + GRACE)
        for n in SAY:
            if len(w.edges(n, t0, w.t + 1)) > 1:
                w.fail("exchange %d: %s changed more than once within symbol %d of the reply" % (k, n, len(symbols)))
        state = say_state(w)
        symbols.append(state ^ w.log["say"])
        w.log["say"] = state
        if symbols[-1] == CLOSE:
            w.log["windows"].append((first, w.t))
            return symbols, max(e[0] for n in SAY for e in w.edges(n, t0, w.t + 1))
        if len(symbols) >= 60:
            w.fail("exchange %d: the reply goes on without a CLOSE" % k)
        got = yield from w.change(SAY, t0 + 75 + GRACE - w.t)
        if got is None:
            w.fail("exchange %d: nothing followed symbol %d of the reply in time: the spacing of symbols is at most "
                   "75 ticks and only CLOSE ends a reply" % (k, len(symbols) - 1))
        if w.t < t0 + 50 - GRACE:
            w.fail("exchange %d: an edge came %d ticks after the start of symbol %d of the reply: the wires of one "
                   "symbol change within 6 ticks and the spacing of symbols is at least 50 ticks"
                   % (k, w.t - t0, len(symbols) - 1))


def compare(w, k, symbols, head, kind, tag, payload, pq):
    """Checks the contents of a reply."""
    def wrong(what, got, want):
        w.fail("exchange %d: wrong reply field: %s is %s instead of %s" % (k, what, got, want))

    if symbols[0] != OPEN:
        w.fail("exchange %d: the reply does not begin with OPEN" % k)
    parts = [[]]
    for m in symbols[1:-1]:
        if m == OPEN:
            w.fail("exchange %d: OPEN inside the reply" % k)
        if m == JOIN:
            parts.append([])
        else:
            parts[-1].append(m)
    if len(parts) != 3:
        w.fail("exchange %d: the reply has %d JOIN marks instead of 2" % (k, len(parts) - 1))
    if len(parts[0]) != 8:
        w.fail("exchange %d: the header of the reply has %d digits instead of 8" % (k, len(parts[0])))
    a, b = to_bytes(parts[0])
    if a & 15 != head:
        wrong("the head number", a & 15, head)
    if a >> 4 != kind:
        wrong("the kind", a >> 4, kind)
    if b & 15 != tag:
        wrong("the tag", b & 15, tag)
    if b >> 4 != len(payload):
        wrong("the count", b >> 4, len(payload))
    if len(parts[1]) != 4 * len(payload):
        wrong("the number of payload digits", len(parts[1]), 4 * len(payload))
    got = to_bytes(parts[1])
    if got != payload:
        wrong("the payload", got, payload)
    if len(parts[2]) != 8:
        wrong("the number of check digits", len(parts[2]), 8)
    got, want = to_bytes(parts[2]), list(walk(pq, [a, b] + payload))
    if got != want:
        wrong("the check", got, want)


# ---------------------------------------------------------------- the plan of a run
def make_plan(rng):
    """Returns [(case, [spoilt messages before it])] with every case in every run."""
    refusals = ["low", "high", "range"]
    refusals[rng.randint(0, 2)] += "_all"       # reasons 1, 2 and 3 are still each answered once
    cases = ["look", "move", "halt", "halt_all", "odd"] + refusals + ["note"] * 4
    rng.shuffle(cases)
    # The answered STORE overwrites a nonzero byte; the FETCH shows whether any refused or spoilt STORE was written.
    notes = iter(["store_all", "store", "store_refused", "fetch"])
    cases = [next(notes) if c == "note" else c for c in cases]
    before_fetch = ["check", "foreign_store"]
    rng.shuffle(before_fetch)
    tricks = ["digit", "cut", "cut_end", "lost", "extra", "join", "foreign", "foreign_bad"]
    rng.shuffle(tricks)
    counts = [2, 2, 1, 1, 1, 1, 0, 0, 0, 0, 0]
    rng.shuffle(counts)
    plan = []
    for c in cases:
        if c == "fetch":
            plan.append((c, before_fetch))
        else:
            plan.append((c, [tricks.pop() for _ in range(counts.pop())]))
    return plan


def other_store(rng, note, at):
    """A STORE payload that would visibly change the notebook at place ``at``."""
    size = rng.randint(1, min(8, 16 - at))
    return [at, note[at] ^ rng.randint(1, 255)] + [rng.randint(0, 255) for _ in range(size - 1)]


def spoilt(rng, trick, head, note, at):
    """Returns (symbols, "damaged" or "foreign")."""
    if trick.startswith("foreign"):
        head = rng.choice([h for h in range(15) if h != head])
    kind = STORE if trick in ("check", "foreign_store") else rng.choice((STORE, STORE, MOVE, LOOK, HALT))
    data = []
    if kind == STORE:
        data = other_store(rng, note, at)
    elif kind == MOVE:
        data = [rng.randint(0, 255) for _ in range(3)]
    s, _ = encode(head, kind, rng.randint(0, 15), data)
    if trick in ("foreign", "foreign_store"):
        return s, "foreign"
    n = 4 * len(data)
    body = list(range(1, 9)) + list(range(10, 10 + n))
    tail = list(range(11 + n, 19 + n))
    if trick == "digit":
        i = rng.choice(body[2:])
        s[i] = rng.choice([m for m in DIGIT if m != s[i]])
    elif trick in ("check", "foreign_bad"):
        i = rng.choice(tail)
        s[i] = rng.choice([m for m in DIGIT if m != s[i]])
    elif trick == "cut":
        s = s[:rng.randint(2, len(s) - 2)]
    elif trick == "cut_end":
        s = s[:-1]
    elif trick == "lost":
        del s[rng.choice(body + tail)]
    elif trick == "extra":
        i = rng.choice(body + tail)
        s.insert(i, s[i])
    elif trick == "join":
        del s[rng.choice((9, 10 + n))]
    return s, "damaged"


def good(rng, case, txn, note, spot, edge):
    """Returns (kind, payload) of the good request of a case.

    ``spot``: place of the answered STORE; ``edge``: place of the refused STORE. The FETCH covers both."""
    def word(v):
        return [v & 255, v >> 8]

    low, high = txn["low"], txn["high"]
    if case == "look":
        return LOOK, []
    if case == "halt":
        return HALT, []
    if case == "move":
        return MOVE, word(rng.choice((low, high, rng.randint(low, high), rng.randint(low, high)))) + [rng.randint(0, 255)]
    if case == "low":
        return MOVE, word(rng.choice((low - 1, rng.randint(0, low - 1)))) + [rng.randint(0, 255)]
    if case == "high":
        return MOVE, word(rng.choice((high + 1, rng.randint(high + 1, 65535)))) + [rng.randint(0, 255)]
    if case == "store_first":
        at = rng.randint(max(0, spot - 7), spot)
        new = [rng.randint(0, 255) for _ in range(rng.randint(spot - at + 1, min(8, 16 - at)))]
        new[spot - at] = rng.randint(1, 255)
        return STORE, [at] + new
    if case == "store":
        return STORE, [spot] + [rng.randint(0, 255) for _ in range(rng.randint(1, min(8, 16 - spot)))]
    if case == "store_refused":
        size = rng.randint(17 - edge, 8)
        return STORE, [edge, note[edge] ^ rng.randint(1, 255)] + [rng.randint(0, 255) for _ in range(size - 1)]
    if case == "fetch":
        a, b = min(spot, edge), max(spot, edge)
        at = rng.randint(max(0, b - 7), a)
        return FETCH, [at, rng.randint(b - at + 1, min(8, 16 - at))]
    if case == "range":
        size = rng.randint(2, 8)
        at = rng.choice((17 - size, rng.randint(17 - size, 255)))
        return FETCH,rng.choice(([at, size], [rng.randint(0, 7), 0], [rng.randint(0, 7), 9]))
    kind, size = rng.choice(((0, 0), (6, 1), (rng.randint(7, 15), rng.randint(0, 9)),
                             (LOOK, rng.randint(1, 9)), (MOVE, 2), (STORE, 1), (FETCH, 3), (HALT, 1)))
    return kind, [rng.randint(0, 255) for _ in range(size)]


# ---------------------------------------------------------------- peers
def clerk(w, txns):
    """Notes when the user asked for each exchange."""
    for k in range(len(txns)):
        while w.txn < k:
            yield ("c", ("*",), None)
        w.log["asked"].append(w.t)


def controller(w, txns):
    for n in SAY + ("RDY",):
        if w.level(n):
            w.fail("%s is not at its idle level 0 after the setup" % n)
    note = [0] * 16
    spot = w.rng.randint(2, 15)
    edge = w.rng.randint(9, min(15, spot + 7))
    for k, (case, tricks) in enumerate(make_plan(w.rng)):
        txn = txns[k]
        yield from w.begun(k)
        yield from quiet(w, w.t + w.span(300, 800, 2000),
                         "exchange %d: the reply wires moved before any request was sent" % k)
        want = {"kind": 0, "tag": 0, "to_all": 0, "data": [], "refused": 0, "damaged": 0, "foreign": 0}
        first = None
        to_all = case.endswith("_all")
        sort_of = "store_first" if case == "store_all" else case[:-4] if to_all else case
        kind, data = good(w.rng, sort_of, txn, note, spot, edge)
        for trick in tricks:
            symbols, sort = spoilt(w.rng, trick, txn["head"], note, spot)
            begin, last = yield from send(w, symbols)
            if first is None:
                first = begin
                w.log["first"].append(first)
            want[sort] += 1
            yield from quiet(w, last + w.span(600, 900, 1500) - 1,      # the next edge shows one tick after drive()
                             "exchange %d: a %s message must not be answered, but the reply wires moved" % (k, sort))
        tag = w.rng.randint(0, 15)
        symbols, pq = encode(ALL if to_all else txn["head"], kind, tag, data)
        begin, last = yield from send(w, symbols)
        if first is None:
            w.log["first"].append(begin)
        refused, payload = serve(txn, note, kind, data)
        want.update(kind=kind, tag=tag, to_all=int(to_all), data=list(data), refused=refused)
        if to_all:
            yield from quiet(w, last + 600,
                             "exchange %d: a message to all heads must not be answered, but the reply wires moved" % k)
        else:
            symbols, last = yield from listen(w, k, last)
            compare(w, k, symbols, txn["head"], REFUSE if refused else kind, tag, payload, pq)
            yield from quiet(w, last + 200, "exchange %d: the reply wires moved after CLOSE of the reply" % k)
        w.log["end"].append(last)
        w.log["want"].append(want)


def peers(w, txns):
    w.log.update(ask=0, say=0, windows=[], asked=[], first=[], end=[], want=[])
    return [clerk(w, txns), controller(w, txns)]


# ---------------------------------------------------------------- the verdict
def check(w, txns, replies):
    log = w.log
    edges = w.edges("RDY")
    rises = [t for t, v in edges if v]
    falls = [t for t, v in edges if not v]
    for k in range(len(txns)):
        if k >= len(rises):
            w.fail("exchange %d was not carried out: RDY did not go high for it" % k)
        if rises[k] < log["asked"][k] - GRACE:
            w.fail("exchange %d: RDY went high before transact was called for it" % k)
        if k and rises[k] < log["end"][k - 1] - GRACE:
            w.fail("exchange %d: RDY went high before exchange %d was over" % (k, k - 1))
        if k >= len(log["want"]):
            w.fail("exchange %d was not completed: RDY went high, but transact returned before its end" % k)
        if k >= len(falls):
            w.fail("exchange %d: RDY did not go low" % k)
        if falls[k] < log["first"][k] - GRACE:
            w.fail("exchange %d: RDY went low before the first edge of the exchange" % k)
        if falls[k] > log["first"][k] + 400 + GRACE:
            w.fail("exchange %d: RDY went low %d ticks after the first edge of the exchange, but at most 400 are allowed"
                   % (k, falls[k] - log["first"][k]))
    if len(rises) > len(txns):
        w.fail("RDY went high again after the last exchange")
    for n in SAY:
        for t, _ in w.edges(n):
            if not any(a <= t <= b for a, b in log["windows"]):
                k = sum(f <= t for f in log["first"]) - 1
                w.fail("exchange %d: %s changed outside a reply" % (max(k, 0), n))
    if len(replies) != len(txns):
        w.fail("transact returned %d times instead of %d" % (len(replies), len(txns)))
    for k, (want, got) in enumerate(zip(log["want"], replies)):
        if not isinstance(got, dict):
            w.fail("exchange %d: transact returned %r instead of a dict" % (k, got))
        if set(got) != set(want):
            w.fail("exchange %d: transact returned a dict with the keys %s instead of %s"
                   % (k, sorted(map(str, got)), sorted(want)))
        for key in want:
            if got[key] != want[key]:
                w.fail("exchange %d: transact returned %r for '%s' instead of %r" % (k, got[key], key, want[key]))
