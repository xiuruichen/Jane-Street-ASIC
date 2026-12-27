"""Test for PLAIT: the peer only listens; everything it hears is decoded and compared in check()."""

WIRES = {"PLA": "out", "PLB": "out"}
IDLE = {}
READY = None
MAX_TICKS = 1_200_000
TAIL = 3000

GRACE = 2
MARK = (150, 170)
SHORT = (52, 68)
LONG = (90, 110)
CLOSE = (150, 170)
SKEW = 10
COPY = (560, 640)
REST = 560
START = 100_000

TYPES = {"reading": 0, "burst": 1, "alarm": 2, "beat": 3}
OTHER = {"PLA": "PLB", "PLB": "PLA"}


def transactions(rng):
    def st():
        return rng.randint(0, 31)

    def reading(lo, hi):
        return {"type": "reading", "station": st(), "channel": rng.randint(0, 15), "value": rng.randint(lo, hi)}

    def burst(samples):
        return {"type": "burst", "station": st(), "channel": rng.randint(0, 7), "samples": samples}

    def alarm(severity):
        return {"type": "alarm", "station": st(), "code": rng.randint(0, 63), "severity": severity}

    def beat():
        return {"type": "beat", "station": st(), "uptime": rng.randint(0, 65535), "supply": rng.randint(0, 255)}

    first = rng.randint(100, 255)
    falling = [first, rng.randint(0, first - 1)] + [rng.randint(0, 255) for _ in range(6)]
    first = rng.randint(1, 200)
    rising = [first, rng.randint(first + 1, 255)] + [rng.randint(0, 255) for _ in range(rng.randint(0, 5))]
    txns = [reading(-2048, -1), reading(0, 2047), reading(-2048, 2047),
            burst(falling), burst(rising),
            alarm(rng.randint(0, 1)), alarm(2), alarm(3),
            beat(), beat()]
    rng.shuffle(txns)
    return txns


def peers(w, txns):
    w.log["start"] = []

    def starts():
        for k in range(len(txns)):
            yield from w.begun(k)
            w.log["start"].append(w.t)

    def patience():
        for k in range(len(txns)):
            yield from w.begun(k)
            if (yield from w.change(("PLA", "PLB"), START + GRACE)) is None:
                w.fail("exchange %d: no frame was sent within %d ticks after transact was called" % (k, START))

    return [starts(), patience()]


def fields_of(txn, seq):
    """[(name, width, value)] of the whole body."""
    out = [("type", 2, TYPES[txn["type"]]), ("seq", 3, seq), ("station", 5, txn["station"])]
    if txn["type"] == "reading":
        out += [("channel", 4, txn["channel"]), ("value", 12, txn["value"] % 4096)]
    elif txn["type"] == "burst":
        s = txn["samples"]
        out += [("channel", 3, txn["channel"]), ("count - 1", 3, len(s) - 1), ("burst byte 0", 8, s[0])]
        out += [("burst byte %d" % i, 8, (s[i] - s[i - 1]) % 256) for i in range(1, len(s))]
    elif txn["type"] == "alarm":
        out += [("code", 6, txn["code"]), ("severity", 2, txn["severity"])]
    else:
        out += [("uptime", 16, txn["uptime"]), ("supply", 8, txn["supply"])]
    return out


def number(bits):
    v = 0
    for b in bits:
        v = 2 * v + b
    return v


def check_bits(body):
    p = [sum(body[j::7]) % 2 for j in range(7)]
    q = [1 - sum(body[j::5]) % 2 for j in range(5)]
    out = []
    for j in range(5):
        out += [p[j], q[j]]
    return out + p[5:]


def inside(t, limits):
    return limits[0] - GRACE <= t <= limits[1] + GRACE


def read_frame(w, who, ev, i, lead, count):
    """Follows one frame from event i on. Returns (bits, tick of the last symbol edge, index after the frame)."""
    level = {"PLA": 0, "PLB": 0}
    t0, wire, _ = ev[i]
    if wire != lead:
        w.fail("%s: the frame must open with a rise of %s, but %s moved first" % (who, lead, wire))
    level[wire] = 1
    i += 1
    if i >= len(ev):
        w.fail("%s: the second opening edge is missing" % who)
    t, wire, _ = ev[i]
    if wire == lead:
        w.fail("%s: the second opening edge must be on %s" % (who, OTHER[lead]))
    if not inside(t - t0, MARK):
        w.fail("%s: MARK between the opening edges is %d ticks, allowed are %d to %d" % ((who, t - t0) + MARK))
    level[wire] = 1
    i += 1
    prev, last, bits = wire, t, []
    for s in range(1, count + 1):
        if i >= len(ev):
            w.fail("%s: the frame stops after %d symbols, it must have %d" % (who, s - 1, count))
        t, wire, v = ev[i]
        gap = t - last
        if inside(gap, SHORT):
            y = 0
        elif inside(gap, LONG):
            y = 1
        else:
            w.fail("%s: the gap before symbol %d of %d is %d ticks, which is neither SHORT (%d to %d) nor LONG (%d to %d)"
                   % ((who, s, count, gap) + SHORT + LONG))
        bits += [int(wire != prev), y]
        level[wire] = v
        prev, last = wire, t
        i += 1
    high = [n for n in ("PLA", "PLB") if level[n]]
    falls = []
    while high:
        if i >= len(ev):
            w.fail("%s: the closing edge of %s is missing" % (who, high[0]))
        t, wire, _ = ev[i]
        if wire not in high:
            w.fail("%s: extra edge on %s %d ticks after the last symbol, before the closing was complete"
                   % (who, wire, t - last))
        if not inside(t - last, CLOSE):
            w.fail("%s: the closing edge of %s comes %d ticks after the last symbol edge, allowed are %d to %d"
                   % ((who, wire, t - last) + CLOSE))
        high.remove(wire)
        falls.append(t)
        i += 1
    if falls and falls[-1] - falls[0] > SKEW + GRACE:
        w.fail("%s: the two closing edges are %d ticks apart, at most %d are allowed"
               % (who, falls[-1] - falls[0], SKEW))
    return bits, last, i


def check(w, txns, replies):
    for n in WIRES:
        if w.trace[n][0][1] != 0:
            w.fail("before exchange 0: %s is not at its idle level 0 after setup" % n)
    events = sorted((t, n, v) for n in WIRES for t, v in w.edges(n))
    start = w.log["start"]
    if len(start) != len(txns) or len(replies) != len(txns):
        w.fail("the run ended before all %d exchanges were made" % len(txns))
    if events and events[0][0] < start[0]:
        w.fail("before exchange 0: %s moved although transact had not been called" % events[0][1])
    before = None                                       # last symbol edge of the exchange before
    for k, txn in enumerate(txns):
        ex = "exchange %d (%s)" % (k, txn["type"])
        end = start[k + 1] if k + 1 < len(txns) else 1 << 60
        ev = [e for e in events if start[k] <= e[0] < end]
        if not ev:
            w.fail("%s: no frame was sent before transact returned" % ex)
        if ev[0][0] - start[k] > START + GRACE:
            w.fail("%s: no frame was sent within %d ticks after transact was called" % (ex, START))
        if before is not None and ev[0][0] - before < REST - GRACE:
            w.fail("%s: REST since the last symbol edge of the exchange before is %d ticks, at least %d are needed"
                   % (ex, ev[0][0] - before, REST))
        fields = fields_of(txn, k % 8)
        body = [(v >> (n - 1 - j)) & 1 for _, n, v in fields for j in range(n)]
        want = check_bits(body)
        copies = 2 if txn["type"] == "alarm" and txn["severity"] >= 2 else 1
        i = 0
        for c in range(copies):
            who = ex if copies == 1 else "%s, copy %d" % (ex, c + 1)
            if c:
                if i >= len(ev):
                    w.fail("%s: copy 2 of the alarm was not sent" % ex)
                gap = ev[i][0] - before
                if not inside(gap, COPY):
                    w.fail("%s: it opens %d ticks after the last symbol edge of copy 1, allowed are %d to %d"
                           % ((who, gap) + COPY))
            bits, before, i = read_frame(w, who, ev, i, "PLB" if c else "PLA", (len(body) + 12) // 2)
            at = 0
            for name, n, v in fields:
                got = number(bits[at:at + n])
                if got != v:
                    w.fail("%s: field %s was sent as %d, it must be %d" % (who, name, got, v))
                at += n
            if bits[at:] != want:
                w.fail("%s: the check bits were sent as %s, the rule gives %s"
                       % (who, "".join(map(str, bits[at:])), "".join(map(str, want))))
        if i < len(ev):
            w.fail("%s: extra edge on %s after the exchange was complete, %d ticks after its last symbol edge"
                   % (ex, ev[i][1], ev[i][0] - before))
        good = {"seq": k % 8, "check": number(want)}
        got = replies[k]
        if not isinstance(got, dict) or got != good or any(type(v) is not int for v in got.values()):
            w.fail("%s: transact returned %r, it must return %r" % (ex, got, good))
