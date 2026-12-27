"""Test for MOORLINE: the peer listens to WAKE, LEFT and RIGHT and never drives anything."""

WIRES = {"WAKE": "out", "LEFT": "out", "RIGHT": "out"}
IDLE = {}
READY = None
MAX_TICKS = 1_200_000
TAIL = 3000

GRACE = 2
GIVE_UP = 150_000
SKEW = 6
DIVIDER = 8
LOAD, ALARM, LABEL, TRACE, ALIVE = 1, 2, 3, 4, 5


# ---- what the user is told ----
def transactions(rng):
    def load(lo, hi):
        return {"kind": LOAD, "station": rng.randint(0, 63), "line": rng.randint(0, 7),
                "tension": rng.randint(0, 32767), "trend": rng.randint(lo, hi)}

    def alarm():
        return {"kind": ALARM, "station": rng.randint(0, 63), "line": rng.randint(0, 7),
                "cause": rng.randint(0, 7), "peak": rng.randint(0, 32767)}

    def label(n):
        return {"kind": LABEL, "station": rng.randint(0, 63), "line": rng.randint(0, 7),
                "text": "".join(chr(rng.randint(32, 95)) for _ in range(n))}

    def trace(n):
        return {"kind": TRACE, "station": rng.randint(0, 63), "line": rng.randint(0, 7),
                "readings": [rng.randint(0, 4095) for _ in range(n)]}

    txns = [load(-256, -1), load(0, 255), load(-256, 255), alarm(), alarm(),
            label(8), label(rng.randint(1, 7)), trace(8), trace(rng.randint(1, 7)),
            {"kind": ALIVE, "station": rng.randint(0, 63)}]
    rng.shuffle(txns)
    return txns


# ---- what must be sent ----
def _number(label, value, count):
    out = []
    for i in range(count):
        name = label if count == 1 else "%s (figure %d of %d)" % (label, i + 1, count)
        out.append((name, (value >> (3 * (count - 1 - i))) & 7))
    return out


def _expected(txn, tally, copy):
    """Returns ([(label, figure)], check) of one frame; dividers have the value 8."""
    kind = txn["kind"]
    head = (_number("kind", kind, 1) + _number("copy", copy, 1) + _number("tally", tally, 1)
            + _number("station", txn["station"], 2))
    body = []
    if kind != ALIVE:
        body += _number("line", txn["line"], 1)
    if kind == LOAD:
        body += _number("tension", txn["tension"], 5) + _number("trend + 256", txn["trend"] + 256, 3)
    elif kind == ALARM:
        body += _number("cause", txn["cause"], 1) + _number("peak", txn["peak"], 5)
    elif kind == LABEL:
        body += _number("number of characters - 1", len(txn["text"]) - 1, 1)
        for i, c in enumerate(txn["text"]):
            body += _number("character %d" % (i + 1), ord(c) - 32, 2)
    elif kind == TRACE:
        body += _number("number of readings - 1", len(txn["readings"]) - 1, 1)
        for i, r in enumerate(txn["readings"]):
            body += _number("reading %d" % (i + 1), r, 4)
    total = sum((f + 1) * (7 + 11 * i) for i, (_, f) in enumerate(head + body))
    check_value = 4092 - total % 4093
    figures = (head + [("divider after the header", DIVIDER)] + body + [("divider after the body", DIVIDER)]
               + _number("check field", check_value, 4))
    return figures, check_value


# ---- the peer ----
def _begins(w, txns):
    for k in range(len(txns)):
        yield from w.begun(k)
        w.log["begin"].append(w.t)


def _listen(w, txns):
    for k in range(len(txns)):
        yield from w.begun(k)
        if (yield from w.wait("WAKE", 1, GIVE_UP)) is None:
            w.fail("exchange %d: no message was sent, WAKE did not rise within %d ticks" % (k, GIVE_UP))
        if w.txn > k:
            w.fail("exchange %d: no message was sent before transact returned" % k)
        if (yield from w.wait("WAKE", 0, 20_000)) is None:
            w.fail("exchange %d: WAKE did not fall after the message" % k)


def _quiet(w):
    """No wire may change while no exchange is running; the closing fall of WAKE may coincide with the return."""
    while True:
        name = yield from w.change(("WAKE", "LEFT", "RIGHT"))
        if w.done >= w.txn and not (name == "WAKE" and w.level("WAKE") == 0):
            if w.txn < 0:
                w.fail("%s changed before the first exchange was asked for" % name)
            w.fail("%s changed after transact had returned for exchange %d" % (name, w.txn))


def peers(w, txns):
    w.log["begin"] = []
    return [_begins(w, txns), _listen(w, txns), _quiet(w)]


# ---- judging the record ----
def _time(w, where, what, got, lo, hi):
    if not lo - GRACE <= got <= hi + GRACE:
        w.fail("%s: %s took %d ticks, allowed are %d to %d" % (where, what, got, lo, hi))


def _steps(w, where, t0, t1):
    """Edges of both lanes gathered into steps: [tick, names, (left, right) afterwards]."""
    edges = sorted([(t, n, v) for n in ("LEFT", "RIGHT") for t, v in w.edges(n, t0, t1)])
    level = {"LEFT": 0, "RIGHT": 0}
    steps = []
    for t, n, v in edges:
        level[n] = v
        now = (level["LEFT"], level["RIGHT"])
        if steps and t - steps[-1][0] <= SKEW + GRACE:
            if n in steps[-1][1]:
                w.fail("%s: %s changed twice within one step" % (where, n))
            steps[-1][1].add(n)
            steps[-1][2] = now
        else:
            steps.append([t, {n}, now])
    return steps


def _frames(w, where, steps, woke):
    """Checks marks and times. Returns the list of frames (each a list of steps 0..2) and the time of the last step."""
    frames, i, last = [], 0, None
    while i < len(steps):
        name = "%s, frame %d" % (where, len(frames) + 1)
        t, wires, now = steps[i]
        if wires != {"LEFT"} or now != (1, 0):
            w.fail("%s: the start mark must begin with a rise of LEFT alone" % name)
        if last is None:
            _time(w, name, "the wake lead from WAKE to LEFT", t - woke, 240, 360)
        else:
            _time(w, name, "the copy gap from the last step of the frame before", t - last, 640, 800)
        if i + 1 >= len(steps) or steps[i + 1][1] != {"RIGHT"}:
            w.fail("%s: in the start mark RIGHT must rise alone after LEFT" % name)
        _time(w, name, "the first part of the start mark", steps[i + 1][0] - t, 84, 108)
        last = steps[i + 1][0]
        i += 2
        if i >= len(steps):
            w.fail("%s: nothing follows the start mark" % name)
        _time(w, name, "the second part of the start mark", steps[i][0] - last, 132, 156)
        data = []
        while i < len(steps) and (not data or steps[i][0] - last <= 96):
            t, wires, now = steps[i]
            if data:
                _time(w, name, "the step interval before step %d" % (len(data) + 1), t - last, 40, 56)
            data.append(2 if len(wires) == 2 else 0 if "LEFT" in wires else 1)
            last = t
            i += 1
        if steps[i - 1][2] != (0, 0):
            if i >= len(steps):
                w.fail("%s: the homing is missing, the lanes were not brought back to low" % name)
            if steps[i][2] != (0, 0):
                w.fail("%s: the homing must bring all high lanes back to low together" % name)
            _time(w, name, "the homing that brings the lanes back to low", steps[i][0] - last, 128, 160)
            i += 1
        frames.append(data)
    return frames, last


def _show(figure):
    return "a divider" if figure == DIVIDER else str(figure)


def _compare(w, name, data, figures):
    got = [3 * a + b for a, b in zip(data[::2], data[1::2])]
    for (label, want), have in zip(figures, got):
        if have != want:
            w.fail("%s: the %s carries %s instead of %s" % (name, label, _show(have), _show(want)))
    if len(data) != 2 * len(figures):
        w.fail("%s: the frame has %d steps after the start mark instead of %d" % (name, len(data), 2 * len(figures)))


def check(w, txns, replies):
    for n in WIRES:
        if w.trace[n][0][1] != 0:
            w.fail("%s was not at its idle level 0 after the setup" % n)
    begin = w.log["begin"] + [1 << 60]
    fell = None
    for k, txn in enumerate(txns):
        where = "exchange %d" % k
        t0, t1 = begin[k], begin[k + 1]
        wake = w.edges("WAKE", t0, t1)
        rises = [t for t, v in wake if v]
        falls = [t for t, v in wake if not v]
        if not rises:
            w.fail("%s: no message was sent, WAKE did not rise" % where)
        if len(rises) > 1:
            w.fail("%s: WAKE rose %d times instead of once" % (where, len(rises)))
        if not falls:
            w.fail("%s: WAKE did not fall before the next exchange or the end" % where)
        if fell is not None and rises[0] - fell < 400 - GRACE:
            w.fail("%s: the rest with WAKE low lasted %d ticks, at least 400 are required" % (where, rises[0] - fell))
        woke, fell = rises[0], falls[0]
        for n in ("LEFT", "RIGHT"):
            if any(not woke <= t <= fell for t, _ in w.edges(n, t0, t1)):
                w.fail("%s: %s changed while WAKE was low" % (where, n))
        steps = _steps(w, where, t0, t1)
        if not steps:
            w.fail("%s: WAKE rose but no frame was sent" % where)
        frames, last = _frames(w, where, steps, woke)

        tally, checks = k % 8, []
        count = 2 if txn["kind"] == ALARM else 1
        for copy in range(count):
            figures, value = _expected(txn, tally, copy)
            checks.append(value)
            if copy < len(frames):
                _compare(w, "%s, frame %d" % (where, copy + 1), frames[copy], figures)
        if len(frames) != count:
            w.fail("%s: the number of frames is %d instead of %d" % (where, len(frames), count))
        _time(w, where, "the wake end from the last step to the fall of WAKE", fell - last, 216, 264)
        want = {"tally": tally, "checks": checks}
        if replies[k] != want:
            w.fail("%s: transact returned %r instead of %r" % (where, replies[k], want))
