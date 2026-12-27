"""Test for a Ringstep device (see sheet.md). The peer is the listener."""

WIRES = {"D0": "out", "D1": "out", "D2": "out", "REQ": "out", "ACK": "in"}
IDLE = {"ACK": 0}
READY = None
# Slowest run that the sheet allows: 254 steps in 10 frames.
#   listener 244 * 600 + 10 * 8000 = 226_400, recovery 244 * 1000 = 244_000, start and finish times 600_000,
#   user's pauses and tail about 34_000: together about 1_105_000
MAX_TICKS = 1_200_000
TAIL = 3000

LINES = ("D0", "D1", "D2")
OUTS = LINES + ("REQ",)
GRACE = 2
SETUP, HOLD, RECOVERY = 20, 10, 40
START_MAX, RECOVERY_MAX = 100_000, 1000
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ .,-/?"
TYPES = {"beacon": 32, "sample": 33, "series": 34, "note": 35}


def transactions(rng):
    def text(n):
        return "".join(rng.choice(LETTERS) for _ in range(n))

    def series(n):
        return {"kind": "series", "channel": rng.randint(0, 31), "values": [rng.randint(0, 1023) for _ in range(n)]}

    low = rng.randint(0, 31)
    high = (low + rng.randint(1, 31)) % 32              # the two quintets always differ
    txns = [
        {"kind": "beacon", "station": low + 32 * high},
        {"kind": "beacon", "station": rng.randint(0, 1023)},
        {"kind": "sample", "channel": rng.randint(0, 31), "value": rng.choice((-524288, 524287))},
        {"kind": "sample", "channel": rng.randint(0, 31), "value": rng.randint(-524287, -1)},
        {"kind": "sample", "channel": rng.randint(0, 31), "value": rng.randint(1000, 524286)},
        series(1),
        series(8),
        series(rng.randint(2, 5)),
        {"kind": "note", "text": text(16)},
        {"kind": "note", "text": text(rng.randint(1, 6))},
    ]
    urgent = [0, 1] * 5
    rng.shuffle(urgent)
    for txn, u in zip(txns, urgent):
        txn["urgent"] = u
    rng.shuffle(txns)
    return txns


def quintets(number, count):
    return [(number >> (5 * i)) & 31 for i in range(count)]


def expected(txn, k):
    """The characters of the frame as (field name, value), and the check."""
    kind = txn["kind"]
    out = [("message type", TYPES[kind]), ("flags field", k % 8 + 8 * txn["urgent"])]

    def put(name, number, count=1):
        out.extend((name, q) for q in quintets(number, count))

    if kind == "beacon":
        put("station field", txn["station"], 2)
    elif kind == "sample":
        put("channel field", txn["channel"])
        put("value field", txn["value"] & 0xFFFFF, 4)
    elif kind == "series":
        put("channel field", txn["channel"])
        put("number of values", len(txn["values"]))
        for i, v in enumerate(txn["values"]):
            put("series value %d" % i, v, 2)
    else:
        put("number of letters", len(txn["text"]))
        for i, c in enumerate(txn["text"]):
            put("letter %d" % i, LETTERS.index(c))
    s = 341
    for _, c in out:
        y = ((s ^ c) * 45 + 7) % 1024
        s = (y % 32) * 32 + y // 32
    put("check field", s, 2)
    return out, s


def listener(w, txns):
    log = w.log
    log["complete"], log["steps"], log["closed"] = 0, 0, 0
    for n in OUTS:
        if w.trace[n][0][1] != 0:
            w.fail("before exchange 0: %s is not at its idle level 0 after setup" % n)
    for k, txn in enumerate(txns):
        yield from w.begun(k)
        for n in OUTS:
            if w.edges(n, log["closed"] + 1, w.t - GRACE):
                w.fail("exchange %d: %s changed before transact was called for this exchange" % (k, n))
        chars, _ = expected(txn, k)
        total = 2 * len(chars) + 2
        slow = w.rng.randint(2, total - 1)              # the listener stalls once in every frame
        acked, before, digit = None, 0, 0
        log["steps"] = 0
        for i in range(1, total + 1):
            where = "exchange %d, step %d of %d" % (k, i, total)
            want = i & 1
            limit = START_MAX if i == 1 else RECOVERY_MAX
            if (yield from w.wait("REQ", want, limit + GRACE + 1)) is None:
                w.fail("%s: no REQ edge within %d ticks after %s"
                       % (where, limit, "the call of transact" if i == 1 else "the last ACK edge"))
            asked = w.trace["REQ"][-1][0]
            since = log["closed"] if acked is None else acked
            moved = {n: [t for t, _ in w.edges(n, since + 1, asked + 1)] for n in LINES}
            if acked is not None:
                for n in LINES:
                    if moved[n] and moved[n][0] < acked + HOLD - GRACE:
                        w.fail("%s: hold time broken, %s changed %d ticks after the last ACK edge (at least %d)"
                               % (where, n, moved[n][0] - acked, HOLD))
            for n in LINES:
                if moved[n] and moved[n][-1] > asked - SETUP + GRACE:
                    w.fail("%s: setup time broken, %s changed %d ticks before the REQ edge (at least %d)"
                           % (where, n, asked - moved[n][-1], SETUP))
                if len(moved[n]) > 1:
                    w.fail("%s: %s changed more than once for this step" % (where, n))
            if acked is not None and asked - acked < RECOVERY - GRACE:
                w.fail("%s: recovery time broken, REQ changed %d ticks after the last ACK edge (at least %d)"
                       % (where, asked - acked, RECOVERY))
            pos = sum(w.level(n) << b for b, n in enumerate(LINES))

            delay = w.span(2000, 4000, 8000) if i == slow else w.span(20, 100, 600)
            yield from w.until(asked + delay - 1)
            early = w.done >= k
            w.drive("ACK", want)
            yield from w.sleep(1)
            acked = w.t
            for n in OUTS:
                if w.edges(n, asked + 1, acked + 1):
                    w.fail("%s: %s changed before ACK had answered this step" % (where, n))
            if early:
                w.fail("%s: transact ended although the frame was not over" % where)
            log["steps"] = i

            move = (pos - before) % 8
            before = pos
            if i == 1:
                if pos != 7:
                    w.fail("%s: the opening step must show position 7, not %d" % (where, pos))
            elif i == total:
                if pos != 0:
                    w.fail("%s: the closing step must show position 0, not %d" % (where, pos))
            elif move in (0, 7):
                w.fail("%s: a move of %d is not allowed inside a character" % (where, move))
            elif i % 2 == 0:
                digit = move - 1
            else:
                name, value = chars[i // 2 - 1]
                got = 6 * digit + move - 1
                if got != value:
                    w.fail("%s: the %s is wrong, character %d was received" % (where, name, got))
        log["closed"] = acked
        log["complete"] = k + 1
        log["steps"] = 0


def peers(w, txns):
    return [listener(w, txns)]


def check(w, txns, replies):
    k = w.log["complete"]
    if k < len(txns):
        if w.log["steps"]:
            w.fail("exchange %d: the frame stopped after step %d" % (k, w.log["steps"]))
        w.fail("exchange %d: no frame was sent" % k)
    for n in OUTS:
        if w.edges(n, w.log["closed"] + 1):
            w.fail("exchange %d: %s changed after the frame was over" % (len(txns) - 1, n))
    if len(replies) != len(txns):
        w.fail("exchange %d: transact returned nothing" % len(replies))
    for k, (txn, reply) in enumerate(zip(txns, replies)):
        chars, s = expected(txn, k)
        want = {"steps": 2 * len(chars) + 2, "check": s}
        if not isinstance(reply, dict) or set(reply) != set(want):
            w.fail("exchange %d: transact returned %r, not a dict with the keys steps and check" % (k, reply))
        for key in ("steps", "check"):
            if type(reply[key]) is not int or reply[key] != want[key]:
                w.fail("exchange %d: transact returned a wrong value for %s: %r" % (k, key, reply[key]))
