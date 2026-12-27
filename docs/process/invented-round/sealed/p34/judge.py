"""Test of a Quintflip probe. The peer only listens; the recorded wires are judged in check()."""
import itertools

LINES = ("L0", "L1", "L2", "L3", "L4")
WIRES = {n: "out" for n in LINES}
IDLE = {}
READY = None
MAX_TICKS = 1_200_000
TAIL = 3000

GRACE = 2
SKEW = 8
OPENING = (160, 200)
SYMBOL = (50, 70)
CLOSING = (150, 210)
PAUSE = 600
START = 100_000

POLY, FIRST = 0x9A5, 0x6C3
TYPES = {"alive": 0, "reading": 1, "burst": 2, "event": 3}


def flips(nibble):
    """Set of wires that flip for a nibble; bit b stands for wire Lb."""
    return 0x10 | (nibble ^ 0xF) if bin(nibble).count("1") <= 2 else nibble


NIBBLE = {flips(n): n for n in range(16)}


def crc(nibbles):
    reg = FIRST
    for n in nibbles:
        for b in (3, 2, 1, 0):
            top = (reg >> 11) ^ (n >> b & 1)
            reg = reg << 1 & 0xFFF
            if top:
                reg ^= POLY
    return reg


def sequence(k):
    return 0 if k == 0 else (k - 1) % 7 + 1


def body_of(txn):
    def word(v):
        return [v >> 8 & 0xFF, v & 0xFF]

    kind = txn["type"]
    if kind == "alive":
        return word(txn["uptime"])
    if kind == "event":
        return [txn["code"], txn["time"] >> 16 & 0xFF] + word(txn["time"])
    head = [txn["channel"] << 4 | txn["scale"] & 0xF]
    if kind == "reading":
        return head + word(txn["value"])
    return head + [txn["interval"]] + [b for s in txn["samples"] for b in word(s)]


def frame(txn, k):
    """(field name, nibble) for every symbol, and the check."""
    body = body_of(txn)
    out = [("type", TYPES[txn["type"]]), ("urgent and sequence", txn["urgent"] << 3 | sequence(k)),
           ("probe", txn["probe"]), ("length", len(body))]
    for b in body:
        out += [("body", b >> 4), ("body", b & 0xF)]
    c = crc([n for _, n in out])
    out += [("check field", c >> s & 0xF) for s in (8, 4, 0)]
    return out, c


def last_levels(txn, k):
    state = 0x1F
    for _, n in frame(txn, k)[0]:
        state ^= flips(n)
    return state


def transactions(rng):
    def make(kind, urgent, **more):
        return dict({"type": kind, "urgent": urgent, "probe": rng.randint(0, 15)}, **more)

    def spot():
        return {"channel": rng.randint(0, 15)}

    def samples(n):
        out = [rng.randint(-32768, 32767) for _ in range(n - 2)]
        out += [rng.randint(-32768, -1), rng.randint(256, 32767)]
        rng.shuffle(out)
        return out

    txns = [
        make("alive", 0, uptime=rng.randint(0, 65535)),
        make("alive", rng.randint(0, 1), uptime=rng.randint(256, 65535)),
        make("reading", 0, **spot(), scale=rng.randint(-8, -1), value=rng.randint(256, 32767)),
        make("reading", 1, **spot(), scale=rng.randint(0, 7), value=rng.randint(-32768, -1)),
        make("reading", rng.randint(0, 1), **spot(), scale=rng.randint(-8, 7), value=rng.randint(-200, 200)),
        make("burst", 0, **spot(), scale=rng.randint(-8, -1), interval=rng.randint(1, 255), samples=samples(2)),
        make("burst", 1, **spot(), scale=rng.randint(0, 7), interval=rng.randint(1, 255), samples=samples(6)),
        make("burst", rng.randint(0, 1), **spot(), scale=rng.randint(-8, 7), interval=rng.randint(1, 255),
             samples=samples(rng.randint(3, 5))),
        make("event", 1, code=rng.randint(0, 255), time=rng.randint(65536, 16777215)),
        make("event", 0, code=rng.randint(0, 255), time=rng.randint(0, 16777215)),
    ]
    special = txns[0]
    rng.shuffle(txns)
    # One frame of every run ends with all wires at 0, so that it has no return change.
    k = next(i for i, t in enumerate(txns) if t is special)
    first = special["uptime"]
    for i in range(65536):
        special["uptime"] = (first + i) & 0xFFFF
        if last_levels(special, k) == 0:
            break
    return txns


def peers(w, txns):
    w.log["begin"] = []         # tick at which each exchange was asked for
    w.log["done"] = {}          # tick of an edge -> last exchange that was finished by then

    def calls():
        for k in range(len(txns)):
            yield from w.begun(k)
            w.log["begin"].append(w.t)

    def recorder():
        while True:
            yield from w.change(LINES)
            w.log["done"][w.t] = w.done

    def patience():
        for k in range(len(txns)):
            yield from w.begun(k)
            if (yield from w.change(LINES, START + 10)) is None:
                w.fail("exchange %d: no opening change within %d ticks after transact was called" % (k, START))

    return [calls(), recorder(), patience()]


def changes_of(w, k, edges):
    """Groups edges into changes: [first tick, last tick, set of wires as bits]."""
    out = []
    for t, i, _ in edges:
        if out and t - out[-1][0] <= SKEW + GRACE:
            if out[-1][2] >> i & 1:
                w.fail("exchange %d: L%d has two edges within one change" % (k, i))
            out[-1][1] = t
            out[-1][2] |= 1 << i
        else:
            if out and t - out[-1][0] <= 30:
                w.fail("exchange %d: edges that belong to one change are %d ticks apart, allowed are %d"
                       % (k, t - out[-1][0], SKEW))
            out.append([t, t, 1 << i])
    return out


def in_range(ticks, limits):
    return limits[0] - GRACE <= ticks <= limits[1] + GRACE


def check(w, txns, replies):
    for n in LINES:
        if w.trace[n][0][1] != 0:
            w.fail("%s is not at its idle level 0 after setup" % n)
    edges = sorted((t, i, v) for i, n in enumerate(LINES) for t, v in w.edges(n))
    begin = w.log["begin"]
    if len(begin) != len(txns):
        w.fail("only %d of %d exchanges were begun" % (len(begin), len(txns)))
    if edges and edges[0][0] < begin[0]:
        w.fail("L%d changed before the first exchange was asked for" % edges[0][1])
    before = None
    for k, (start, end) in enumerate(itertools.zip_longest(begin, begin[1:], fillvalue=1 << 60)):
        before = check_frame(w, txns[k], k, start, [e for e in edges if start <= e[0] < end], before)
    if len(replies) != len(txns):
        w.fail("transact returned %d times for %d exchanges" % (len(replies), len(txns)))
    for k, (txn, got) in enumerate(zip(txns, replies)):
        want = {"seq": sequence(k), "check": frame(txn, k)[1]}
        if not isinstance(got, dict) or got != want or any(type(v) is not int for v in got.values()):
            w.fail("exchange %d: transact returned %r instead of %r" % (k, got, want))


def check_frame(w, txn, k, start, edges, before):
    """Judges the frame of one exchange. Returns the tick of its last edge."""
    if not edges:
        w.fail("exchange %d: nothing was sent" % k)
    want, _ = frame(txn, k)
    groups = changes_of(w, k, edges)
    t0, _, wires = groups[0]
    if t0 - start > START + GRACE:
        w.fail("exchange %d: the opening change came %d ticks after transact was called, allowed are %d"
               % (k, t0 - start, START))
    if before is not None and t0 - before < PAUSE - GRACE:
        w.fail("exchange %d: the pause before the frame was %d ticks, at least %d are needed" % (k, t0 - before, PAUSE))
    if wires != 0x1F:
        w.fail("exchange %d: the opening change did not raise all five wires" % k)

    state, last = 0x1F, t0
    for i, (name, nibble) in enumerate(want, 1):
        if i >= len(groups):
            w.fail("exchange %d: the frame ended after %d symbols instead of %d" % (k, i - 1, len(want)))
        t, _, wires = groups[i]
        if i == 1 and not in_range(t - last, OPENING):
            w.fail("exchange %d: the opening hold was %d ticks, allowed are %d to %d" % ((k, t - last) + OPENING))
        if i > 1 and not in_range(t - last, SYMBOL):
            w.fail("exchange %d: symbol %d of %d came %d ticks after the previous symbol, allowed are %d to %d"
                   % ((k, i, len(want), t - last) + SYMBOL))
        if wires not in NIBBLE:
            w.fail("exchange %d: symbol %d (%s) flips fewer than three wires" % (k, i, name))
        if NIBBLE[wires] != nibble:
            w.fail("exchange %d: symbol %d (%s) carries %X instead of %X" % (k, i, name, NIBBLE[wires], nibble))
        state ^= wires
        last = t

    rest = groups[len(want) + 1:]
    if state:
        if not rest:
            w.fail("exchange %d: the wires did not return to rest after the last symbol" % k)
        t, _, wires = rest.pop(0)
        if not in_range(t - last, CLOSING):
            w.fail("exchange %d: the closing hold after the last of %d symbols was %d ticks, allowed are %d to %d"
                   % ((k, len(want), t - last) + CLOSING))
        if wires != state:
            w.fail("exchange %d: the wires did not return to rest in one change after the closing hold" % k)
    if rest:
        w.fail("exchange %d: more was sent after the end of the frame" % k)
    for t, _, _ in edges:
        if w.log["done"].get(t, -1) >= k:
            w.fail("exchange %d: transact returned before the frame was over" % k)
    return edges[-1][0]
