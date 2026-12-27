"""Test for HOPLINE: plays the recorder, which listens to the two lines P and Q."""

WIRES = {"P": "out", "Q": "out"}
IDLE = {}
READY = None
MAX_TICKS = 1_200_000
TAIL = 4000

LINES = ("P", "Q")
TYPES = {"ALIVE": 0, "READING": 1, "ALARM": 2, "LABEL": 3}
GRACE = 2
TOL = 8                                 # every gap inside a frame: nominal +- TOL
GAPS = {0: (160, 60, 100), 1: (320, 120, 200)}      # slow -> opening and closing, short, long
QUIET = 600
COPY_MAX = 1000
PATIENCE = 100_000                      # ten such starts, all frames and the user's pauses fit into MAX_TICKS
LOST = 2500                             # no edge for so long inside an exchange: it will not come


def crc14(data):
    r = 0x1A5C
    for byte in data:
        for i in range(8):
            f = (r ^ (byte >> i)) & 1
            r >>= 1
            if f:
                r ^= 0x2D49
    return r


def body_of(txn):
    """List of (name of the byte, value)."""
    kind = txn["type"]
    if kind == "ALIVE":
        s = txn["supply"]
        return [("supply, low byte", s & 255), ("supply, high byte", s >> 8), ("temperature", txn["temp"] & 255)]
    if kind == "READING":
        s = txn["samples"]
        bits = 0
        for i, v in enumerate(s):
            bits |= (v & 0xFFF) << (12 * i)
        out = [("channel byte", txn["channel"] | (len(s) - 1) << 4)]
        for i in range((3 * len(s) + 1) // 2):
            out.append(("packed samples, byte %d" % i, (bits >> (8 * i)) & 255))
        return out
    if kind == "ALARM":
        v, a = txn["value"] & 0xFFFF, txn["age"]
        return [("code", txn["code"]), ("value, low byte", v & 255), ("value, high byte", v >> 8),
                ("age, low byte", a & 255), ("age, high byte", a >> 8)]
    return [("character %d" % i, ord(c)) for i, c in enumerate(txn["text"])]


def frame_of(txn, seq, copy):
    """The bytes of a frame as (name, value), and its check value."""
    body = body_of(txn)
    head = TYPES[txn["type"]] | copy << 2 | txn["slow"] << 3 | seq << 5
    out = [("header byte", head), ("length byte", len(body) | txn["station"] << 5)] + body
    return out, crc14([v for _, v in out])


def transactions(rng):
    def samples(n):
        return [rng.randint(-2048, 2047) for _ in range(n)]

    def text(n):
        return "".join(chr(rng.randint(0x20, 0x7E)) for _ in range(n))

    def alive(slow):
        low = rng.randint(0, 255)
        high = (low + rng.randint(1, 255)) % 256        # the two bytes always differ
        return {"type": "ALIVE", "slow": slow, "supply": high << 8 | low, "temp": rng.randint(-128, 127)}

    def alarm(slow, negative):
        value = rng.randint(-32768, -1) if negative else rng.randint(0, 32767)
        return {"type": "ALARM", "slow": slow, "code": rng.randint(0, 255), "value": value, "age": rng.randint(0, 65535)}

    def reading(slow, values):
        return {"type": "READING", "slow": slow, "channel": rng.randint(0, 15), "samples": values}

    out = [
        alive(0),
        alive(1),
        reading(0, samples(1)),
        reading(1, samples(rng.choice((3, 5, 7)))),
        reading(0, [-2048, 2047] + samples(6)),
        alarm(0, True),
        alarm(1, False),
        {"type": "LABEL", "slow": 0, "text": text(12)},
        {"type": "LABEL", "slow": 1, "text": text(rng.randint(1, 4))},
        {"type": "LABEL", "slow": 0, "text": text(rng.randint(5, 11))},
    ]
    for txn in out:
        txn["station"] = rng.randint(0, 7)
    rng.shuffle(out)
    return out


def near(gap, nominal):
    return abs(gap - nominal) <= TOL + GRACE


def next_edge(w, now, timeout, who):
    """Wait for one edge on either line. Returns (tick, line), or None. ``now`` holds the levels known so far."""
    got = yield from w.change(LINES, timeout)
    if got is None:
        return None
    changed = [n for n in LINES if w.level(n) != now[n]]
    if len(changed) == 2:
        w.fail("%s: both lines changed at the same time" % who)
    now[changed[0]] ^= 1
    return w.t, changed[0]


def not_returned(w, k, who):
    if w.done >= k:
        w.fail("%s: transact returned before the closing edge of the last frame of the exchange" % who)


def closing(w, now, k):
    """Wait for the closing edge and watch tick by tick whether transact returns before it.
    Returns (edge or None, tick at which transact was seen to have returned or None)."""
    end, returned = w.t + LOST, None
    while w.t < end:
        e = yield from next_edge(w, now, 1, "exchange %d, closing edge" % k)
        if e is not None:
            return e, returned
        if returned is None and w.done >= k:
            returned = w.t
    return None, returned


def receive(w, now, first, txn, k, copy, who):
    """Receive one frame, whose first edge was ``first``. Returns the tick of its closing edge."""
    opening, short, long_ = GAPS[txn["slow"]]
    seq = k % 8
    not_returned(w, k, who)
    t, line = first
    if line != "P":
        w.fail("%s: the frame must open with a rise of P, but Q changed first" % who)
    e = yield from next_edge(w, now, LOST, who)
    if e is None:
        w.fail("%s: Q did not rise after the rise of P (opener)" % who)
    if e[1] != "Q":
        w.fail("%s: P fell before Q rose (opener)" % who)
    if not near(e[0] - t, opening):
        w.fail("%s: the opening gap was %d ticks, allowed are %d to %d"
               % (who, e[0] - t, opening - TOL, opening + TOL))
    t, line = e
    fields, check = frame_of(txn, seq, copy)
    todo = [(name, v, 8) for name, v in fields] + [("check field", check, 14)]
    total = sum(n for _, _, n in todo) // 2
    step = 0
    for name, want, size in todo:
        got = 0
        for i in range(0, size, 2):
            step += 1
            e = yield from next_edge(w, now, LOST, who)
            if e is None:
                w.fail("%s: the frame stopped after %d of %d steps" % (who, step - 1, total))
            gap = e[0] - t
            if near(gap, long_):
                got |= 2 << i
            elif not near(gap, short):
                w.fail("%s: the gap before step %d of %d (%s) was %d ticks, which is neither short (%d to %d) nor long "
                       "(%d to %d)" % (who, step, total, name, gap, short - TOL, short + TOL, long_ - TOL, long_ + TOL))
            if e[1] != line:
                got |= 1 << i
            t, line = e
        if got != want:
            w.fail("%s: the %s is 0x%02X, but it must be 0x%02X" % (who, name, got, want))
    not_returned(w, k, who)
    high = [n for n in LINES if now[n]]                 # always exactly one, because the number of steps is odd
    e, returned = yield from closing(w, now, k)
    if e is None:
        w.fail("%s: no closing edge, %s stayed high after the last step" % (who, high[0]))
    if e[1] != high[0]:
        w.fail("%s: the closing edge must be on %s, but %s changed" % (who, high[0], e[1]))
    if not near(e[0] - t, opening):
        w.fail("%s: the closing edge came %d ticks after the last step, allowed are %d to %d"
               % (who, e[0] - t, opening - TOL, opening + TOL))
    if returned is not None and e[0] - returned > GRACE:
        w.fail("%s: transact returned %d ticks before the closing edge" % (who, e[0] - returned))
    return e[0]


def recorder(w, txns):
    for n in LINES:
        if w.level(n):
            w.fail("%s is not at its idle level 0 after the setup" % n)
    now = {n: 0 for n in LINES}
    closed = None
    for k, txn in enumerate(txns):
        who = "exchange %d (%s)" % (k, txn["type"])
        while w.txn < k:                                # "*" tells that an exchange was begun
            got = yield from w.change(("*",) + LINES)
            if got is not None and w.txn < k:
                stray(w, k, txns, got)
        changed = [n for n in LINES if w.level(n)]      # an edge in the very tick in which the exchange was noticed
        if len(changed) == 2:
            w.fail("%s: both lines changed at the same time" % who)
        if changed:
            now[changed[0]] = 1
            first = (w.t, changed[0])
        else:
            first = yield from next_edge(w, now, PATIENCE + GRACE, who)
            if first is None:
                w.fail("%s: no frame within %d ticks after transact was called" % (who, PATIENCE))
        if closed is not None and first[0] - closed < QUIET - GRACE:
            w.fail("%s: the frame started %d ticks after the closing edge before it, the quiet time is at least %d"
                   % (who, first[0] - closed, QUIET))
        closed = yield from receive(w, now, first, txn, k, 0, who)
        if txn["type"] == "ALARM":
            who += ", copy"
            first = yield from next_edge(w, now, LOST, who)
            if first is None:
                w.fail("%s: the copy of the frame was not sent" % who)
            pause = first[0] - closed
            if not QUIET - GRACE <= pause <= COPY_MAX + GRACE:
                w.fail("%s: the copy started %d ticks after the closing edge of the first frame, allowed are %d to %d"
                       % (who, pause, QUIET, COPY_MAX))
            closed = yield from receive(w, now, first, txn, k, 1, who)
        w.log["complete"] = k + 1
    got = yield from w.change(LINES)
    if got is not None:
        stray(w, len(txns), txns, got)


def stray(w, k, txns, line):
    if k == 0:
        w.fail("an edge on %s before the first exchange was begun" % line)
    w.fail("exchange %d (%s): an extra edge on %s after the exchange was over on the wires"
           % (k - 1, txns[k - 1]["type"], line))


def peers(w, txns):
    w.log["complete"] = 0
    return [recorder(w, txns)]


def check(w, txns, replies):
    n = w.log["complete"]
    if n < len(txns):
        w.fail("exchange %d (%s): no frame, or not all of it, was on the wires when the run ended" % (n, txns[n]["type"]))
    if len(replies) != len(txns):
        w.fail("transact returned %d times for %d exchanges" % (len(replies), len(txns)))
    for k, (txn, got) in enumerate(zip(txns, replies)):
        copy = 1 if txn["type"] == "ALARM" else 0
        want = {"seq": k % 8, "check": frame_of(txn, k % 8, copy)[1]}
        if not isinstance(got, dict) or got != want or any(type(v) is not int for v in got.values()):
            w.fail("exchange %d (%s): transact returned %r, but it must return %r" % (k, txn["type"], got, want))
