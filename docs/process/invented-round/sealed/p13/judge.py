"""Judge for TENDRIL, the link between a dosing controller (device under test) and a reagent pod (played here)."""
from wires import Fail  # noqa: F401  (part of the interface)

WIRES = {"GRIP": "out", "NUDGE": "out", "NOD": "in", "PA": "bidir0", "PB": "bidir0"}
IDLE = {"NOD": 0}
READY = None
MAX_TICKS = 1_200_000           # out of reach within the rules: all waits 500,000, all the rest below 600,000
TAIL = 6000

GRACE = 2
GIVE_UP = 150_000               # begin of an exchange -> GRIP rises
ALL_WAITS = 500_000             # the same, added up over all exchanges of a run
FIRST = (60, 400)               # GRIP rises -> first NUDGE edge
NEXT = (40, 240)                # NOD edge -> next NUDGE edge, or GRIP falls after the last step
DEADLINE = 540                  # last NOD edge of the answer -> first NUDGE edge of the verdict
SETUP = 30                      # pair steady before the NUDGE edge
FREE = 20                       # wires released before the NUDGE edge of the turn step
ABANDON = (1400, 1700)          # unacknowledged NUDGE edge -> GRIP falls
CLEAR = 100                     # GRIP falls -> NUDGE low, PA and PB released
PAUSE = (400, 900)              # GRIP falls -> GRIP rises for a repeat
BUSY_UNIT, BUSY_EXTRA = 64, 600
ATTEMPTS = 4

POLY, START = 0x5B9, 0x6D2
KIND = {"dose": 0x6, "sense": 0x9, "label": 0x3, "log": 0xC}
DONE, BUSY, DENY, GARBLED = 0x5, 0xA, 0x9, 0x6
QUIT, KEEP, AGAIN = 0, 1, 2
VERDICT = {0: "QUIT", 1: "KEEP", 2: "AGAIN", 3: "3 (undefined)"}
FIRST_TAG = 9


# ---------------------------------------------------------------- coding
def crc(data, reg):
    for byte in data:
        for i in range(8):
            fb = (reg >> 11) ^ (byte >> i & 1)
            reg = reg << 1 & 0xFFF
            if fb:
                reg ^= POLY
    return reg


def to_pairs(data, check):
    out = [byte >> s & 3 for byte in data for s in (0, 2, 4, 6)]
    for i in range(11, 0, -2):
        out.append((check >> i & 1) | (check >> (i - 1) & 1) << 1)
    return out


def to_lines(pairs):
    out, state = [], 0
    for p in pairs:
        state = (state + p) % 4
        out.append(state)
    return out


def order_bytes(txn, tag, n):
    kind = txn["kind"]
    if kind == "dose":
        args = [txn["channel"], txn["volume"] & 255, txn["volume"] >> 8]
    elif kind == "sense":
        args = [txn["channel"]]
    elif kind == "label":
        args = [ord(c) for c in txn["text"]]
    else:
        args = [txn["start"], txn["count"]]
    return [tag << 4 | KIND[kind], n << 4 | len(args)] + args


def field_name(txn, byte):
    if byte < 2:
        return ("head", "count")[byte]
    kind = txn["kind"]
    if kind == "dose":
        return ("channel", "volume", "volume")[byte - 2]
    if kind == "sense":
        return "channel"
    if kind == "label":
        return "text"
    return ("start", "count of log entries")[byte - 2]


def answer_size(txn):
    return {"dose": 2, "sense": 4, "label": 0}.get(txn["kind"], txn.get("count"))


# the worked example of the sheet
assert crc([0x93, 0x01, 0x4B], START) == 0x9E9
assert crc([0x59, 0xB4], 0x9E9) == 0x835
assert to_lines(to_pairs([0x93, 0x01, 0x4B], 0x9E9)) == [3, 3, 0, 2, 3, 3, 3, 3, 2, 0, 0, 1, 2, 0, 3, 0, 1, 3]
assert to_lines(to_pairs([0x59, 0xB4], 0x835)) == [1, 3, 0, 1, 1, 2, 1, 3, 0, 0, 0, 3, 1, 3]


# ---------------------------------------------------------------- what the user asks for
def transactions(rng):
    out = []
    for _ in range(3):
        lo = rng.randint(0, 255)
        hi = rng.choice([x for x in range(256) if x != lo])
        out.append({"kind": "dose", "channel": rng.randint(0, 7), "volume": hi << 8 | lo})
    a = rng.randint(0, 7)
    out.append({"kind": "sense", "channel": a})
    out.append({"kind": "sense", "channel": (a + rng.randint(1, 7)) % 8})
    for size in (rng.randint(1, 5), 8):
        out.append({"kind": "label", "text": "".join(chr(rng.randint(0x20, 0x7E)) for _ in range(size))})
    for count in (rng.randint(1, 4), rng.randint(5, 8)):
        out.append({"kind": "log", "start": rng.randint(0, 255), "count": count})
    rng.shuffle(out)
    return out


# ---------------------------------------------------------------- what the pod will do
def make_plans(rng, txns):
    """One list of attempt outcomes per exchange. Every kind succeeds at least once, both "sense" always do."""
    plans = [None] * len(txns)
    # "damaged x" and "wrongtag x": an answer with the code x that must not be acted on. Each code occurs with both
    # in every run; "deny" and "busy" stay out of attempt 4, where acting on them would look like a plain failure.
    lost = ["busy", "damaged done", "stall", "garbled"]
    damaged = ["damaged deny", "damaged busy"]
    wrongtag = ["wrongtag done", "wrongtag deny", "wrongtag busy"]
    rng.shuffle(damaged)
    rng.shuffle(wrongtag)
    rng.shuffle(lost)
    bad = [["deny"], ["busy", "deny"], lost]
    rng.shuffle(bad)
    for kind, plan in zip(("dose", "label", "log"), bad):
        plans[rng.choice([k for k, t in enumerate(txns) if t["kind"] == kind])] = plan
    # "keepstall", "denystall", "busystall": DONE, DENY or BUSY, but the verdict on it is not acknowledged
    good = [["done"], [wrongtag[0], "keepstall", "done"], [damaged[0], "denystall", "done"],
            ["stall", "garbled", "done"], [wrongtag[1], "busystall", "oddcode", "done"],
            [wrongtag[2], damaged[1], "busy", "done"]]
    rng.shuffle(good)
    for k in range(len(txns)):
        if plans[k] is None:
            plans[k] = good.pop()
    return plans, lost


def make_attempt(rng, txn, tag, n, what, late_stall, data):
    order = order_bytes(txn, tag, n)
    check = crc(order, START)
    code, tag_back, note = DONE, tag, rng.randint(0, 255)
    what, _, carried = what.partition(" ")
    if carried == "deny":
        code = DENY
    elif carried == "busy":                     # long enough that its busy pause cannot pass for the short one
        code, note = BUSY, rng.randint(20, 60)
    pause = PAUSE
    if what == "busy":
        code, note = BUSY, rng.randint(8, 60)
        pause = (note * BUSY_UNIT, note * BUSY_UNIT + BUSY_EXTRA)
    elif what == "busystall":                   # the short pause is due, and no busy pause of this length fits it
        code, note = BUSY, rng.randint(20, 60)
    elif what in ("deny", "denystall"):
        code = DENY
    elif what == "garbled":
        code = GARBLED
    elif what == "oddcode":
        code = rng.choice([c for c in range(16) if c not in (DONE, BUSY, DENY, GARBLED)])
    elif what == "wrongtag":
        tag_back = tag ^ rng.randint(1, 15)
    body = [code << 4 | tag_back, note] + list(data)
    lines = to_lines(to_pairs(body, crc(body, check)))
    if what == "damaged":                       # a short burst behind the status byte: the check always finds it
        i = rng.randrange(8 if code == BUSY else 4, len(lines))     # the note of a BUSY stays long
        lines[i] = (lines[i] + rng.randint(1, 3)) % 4
    pairs = to_pairs(order, check)
    if what in ("done", "stall", "keepstall"):
        verdict = KEEP
    elif what in ("deny", "denystall") or n == ATTEMPTS - 1:
        verdict = QUIT
    else:
        verdict = AGAIN
    stall = None
    total = len(pairs) + len(lines) + 4
    if what in ("keepstall", "denystall"):      # the very last step: everything before it was acknowledged
        stall = total - 1
    elif what == "busystall":
        stall = total - rng.randint(1, 2)
    elif what == "stall":
        stall =rng.randint(len(pairs) + 1, total - 1) if late_stall else rng.randint(0, len(pairs))
    return {"what": what, "pairs": pairs, "lines": lines, "verdict": verdict, "stall": stall, "pause": pause,
            "note": note, "bytes": len(order)}


def prepare(w, txns):
    rng = w.rng
    plans, lost = make_plans(rng, txns)
    signs = [-1, 1]
    rng.shuffle(signs)
    w.log["script"], w.log["want"] = [], []
    for k, (txn, plan) in enumerate(zip(txns, plans)):
        tag, script = (FIRST_TAG + k) % 16, []
        for n, what in enumerate(plan):
            data = [rng.randint(0, 255) for _ in range(answer_size(txn))]
            if what == "done":
                if txn["kind"] == "sense":
                    temp = signs.pop() * rng.randint(1, 1200)
                    data[0], data[1] = temp & 255, temp >> 8 & 255
                elif txn["kind"] == "dose" and data[0] == data[1]:
                    data[0] ^= 1
            script.append(make_attempt(rng, txn, tag, n, what, plan is lost, data))
        want = {"result": "lost", "tries": len(plan), "note": None, "data": None}
        if plan[-1] == "deny":
            want.update(result="denied", note=script[-1]["note"])
        elif plan[-1] == "done":
            want.update(result="done", note=script[-1]["note"])
            if txn["kind"] == "dose":
                want["data"] = data[0] | data[1] << 8
            elif txn["kind"] == "sense":
                want["data"] = [temp, data[2] | data[3] << 8]
            elif txn["kind"] == "log":
                want["data"] = data
        w.log["script"].append(script)
        w.log["want"].append(want)


# ---------------------------------------------------------------- the pod
def bad(w, k, n, text):
    w.fail("exchange %d, attempt %d: %s" % (k, n + 1, text))


def request(w, k, n, i, base, lo, latest, after, late):
    """Wait for the NUDGE edge of step i. Returns its tick."""
    got = yield from w.change(("NUDGE", "GRIP"), latest + GRACE + 1 - w.t)
    if got is None:
        bad(w, k, n, "step %d: %s" % (i, late))
    if not w.level("GRIP"):
        bad(w, k, n, "GRIP fell before step %d, but the attempt was not over" % i)
    if w.t - base < lo - GRACE:
        bad(w, k, n, "step %d: NUDGE changed only %d ticks after %s, the minimum is %d" % (i, w.t - base, after, lo))
    return w.t


def offered(w, k, n, i, t):
    """The device offers a pair at the NUDGE edge at tick t. Returns the state of the two wires."""
    for name in ("PA", "PB"):
        if w.dev[name] is None:
            bad(w, k, n, "step %d: the device does not drive %s although it has to send" % (i, name))
        if w.edges(name, t - SETUP + GRACE + 1, t + 1):
            bad(w, k, n, "step %d: %s was not steady for %d ticks before the NUDGE edge" % (i, name, SETUP))
    return w.level("PA") + 2 * w.level("PB")


def held(w, k, n, i, t, end):
    for name in ("PA", "PB"):
        if w.edges(name, t + 1, end) or any(t < x < end and v is None for x, v in w.drives[name]):
            bad(w, k, n, "step %d: the device did not hold %s until the step was over" % (i, name))


def nod(w, k, n, i, t, tick):
    """Acknowledge step i, requested at tick t, with a NOD edge at the given tick."""
    yield from w.until(tick - 1)
    if w.edges("NUDGE", t + 1):
        bad(w, k, n, "step %d: NUDGE changed again before NOD had answered" % i)
    if w.edges("GRIP", t + 1):
        bad(w, k, n, "step %d: GRIP fell before NOD had answered" % i)
    w.drive("NOD", 1 - w.peer["NOD"])
    return tick


def abandoned(w, k, n, i, t):
    """Step i gets no answer. Returns the tick at which GRIP falls."""
    got = yield from w.change(("NUDGE", "GRIP"), ABANDON[1] + GRACE + 1)
    if got is None:
        bad(w, k, n, "step %d was not acknowledged, but the device did not abandon the attempt within %d ticks"
            % (i, ABANDON[1]))
    if w.level("GRIP"):
        bad(w, k, n, "step %d: NUDGE changed again although NOD had not answered" % i)
    if w.t - t < ABANDON[0] - GRACE:
        bad(w, k, n, "step %d: the device abandoned the attempt %d ticks after the NUDGE edge, the minimum is %d"
            % (i, w.t - t, ABANDON[0]))
    return w.t


def one_attempt(w, k, n, txn, a, rise):
    """Everything between the rise and the fall of GRIP. Returns the tick of the fall."""
    pairs, lines, stall = a["pairs"], a["lines"], a["stall"]
    turn, back = len(pairs), len(pairs) + 1 + len(lines)
    base, state, t_turn, answered = rise, 0, 0, 0
    for i in range(back + 3):
        lo, latest, after = NEXT[0], base + NEXT[1], "NOD"
        late = "NUDGE did not change within %d ticks after NOD" % NEXT[1]
        if i == 0:
            lo, latest, after = FIRST[0], base + FIRST[1], "GRIP rose"
            late = "NUDGE did not change within %d ticks after GRIP rose" % FIRST[1]
        elif i == back + 1:
            latest = answered + DEADLINE
            late = "the verdict missed its deadline of %d ticks after the end of the answer" % DEADLINE
        t = yield from request(w, k, n, i, base, lo, latest, after, late)
        w.log["steps"].add(t)

        sending = i < turn or i > back
        if sending:
            line = offered(w, k, n, i, t)
            if i in (0, back + 1):
                state = 0
            got, state = (line - state) % 4, line
            if i < turn:
                if got != pairs[i]:
                    if i >= 4 * a["bytes"]:
                        bad(w, k, n, "the check field of the order is wrong: its pair %d is %d and should be %d"
                            % (i - 4 * a["bytes"], got, pairs[i]))
                    bad(w, k, n, "pair %d of byte %d (%s) in a byte of the order is %d and should be %d"
                        % (i % 4, i // 4, field_name(txn, i // 4), got, pairs[i]))
            elif i == back + 1:
                if got != a["verdict"]:
                    bad(w, k, n, "the verdict is %s and should be %s" % (VERDICT[got], VERDICT[a["verdict"]]))
            elif got != 3 - a["verdict"]:
                bad(w, k, n, "the second pair of the verdict is %d and should be %d" % (got, 3 - a["verdict"]))
        elif i == turn:
            t_turn = t
            for name in ("PA", "PB"):
                x, v = w.drives[name][-1]
                if v is not None or x > t - FREE + GRACE:
                    bad(w, k, n, "step %d: %s was not released %d ticks before the NUDGE edge of the turn step"
                        % (i, name, FREE))

        if i == stall:
            fall = yield from abandoned(w, k, n, i, t)
            if sending:
                held(w, k, n, i, t, fall)
            return fall

        wait = w.span(40, 80, 120)
        if i == turn:
            yield from w.until(t + w.span(10, 14, wait - 20) - 1)
            w.drive("PA", 0)
            w.drive("PB", 0)
        elif turn < i < back:
            yield from w.until(t + w.span(4, 6, wait - 32) - 1)
            line = lines[i - turn - 1]
            w.drive("PA", line & 1)
            w.drive("PB", line >> 1)
        elif i == back:
            yield from w.until(t + w.span(4, 10, wait - 20) - 1)
            w.release("PA")
            w.release("PB")
        base = yield from nod(w, k, n, i, t, t + wait)
        if sending:
            held(w, k, n, i, t, base)
        if i == back - 1:
            answered = base
        if i == back:
            for name in ("PA", "PB"):
                if any(x > t_turn and v is not None for x, v in w.drives[name]):
                    bad(w, k, n, "the device drove %s while the wires belonged to the pod" % name)

    got = yield from w.change(("NUDGE", "GRIP"), base + NEXT[1] + GRACE + 1 - w.t)
    if got is None:
        bad(w, k, n, "GRIP did not fall within %d ticks after the last NOD edge" % NEXT[1])
    if w.level("GRIP"):
        bad(w, k, n, "NUDGE changed after the last step of the attempt")
    if w.t - base < NEXT[0] - GRACE:
        bad(w, k, n, "GRIP fell only %d ticks after the last NOD edge, the minimum is %d" % (w.t - base, NEXT[0]))
    return w.t


def tidy(w, k, n, fall):
    """The pod goes back to rest, then the device must have done so too."""
    free, low = w.span(5, 30, 100), w.span(20, 50, 100)
    for x, what in sorted([(free, "free"), (low, "low")]):
        yield from w.until(fall + x - 1)
        if what == "low":
            w.drive("NOD", 0)
        else:
            w.release("PA")
            w.release("PB")
    yield from w.until(fall + CLEAR + GRACE)
    if w.level("GRIP"):
        bad(w, k, n, "GRIP rose again less than %d ticks after it fell" % PAUSE[0])
    if w.level("NUDGE"):
        bad(w, k, n, "NUDGE was not low %d ticks after GRIP fell" % CLEAR)
    for name in ("PA", "PB"):
        if w.dev[name] is not None:
            bad(w, k, n, "%s was not released %d ticks after GRIP fell" % (name, CLEAR))


def idle_after_setup(w):
    for name in ("GRIP", "NUDGE"):
        if w.trace[name][0][1]:
            w.fail("before exchange 0: %s was not at its idle level 0 after the setup" % name)
    for name in ("PA", "PB"):
        if w.drives[name][0][1] is not None:
            w.fail("before exchange 0: %s was driven by the device after the setup, it must be released" % name)


def pod(w, txns):
    idle_after_setup(w)                         # first of all: the rest relies on GRIP having been low
    fall, waited = None, 0
    for k, txn in enumerate(txns):
        yield from w.begun(k)
        called = w.t
        script = w.log["script"][k]
        lo, hi = PAUSE[0], None
        for n, a in enumerate(script):
            if not w.level("GRIP"):
                left = min(GIVE_UP, ALL_WAITS - waited) if n == 0 else fall + hi - w.t
                got = yield from w.change("GRIP", left + GRACE + 1)
                if got is None:
                    if n == 0:
                        if left < GIVE_UP:
                            w.fail("exchange %d: the waits from the call of transact to the first rise of GRIP add up to "
                                   "more than %d ticks in this run" % (k, ALL_WAITS))
                        w.fail("exchange %d: GRIP did not rise within %d ticks" % (k, GIVE_UP))
                    if w.done >= k:
                        bad(w, k, n, "the device ended the exchange, but it had to repeat the order")
                    bad(w, k, n, "the pause was too long, GRIP had to rise within %d ticks after it fell" % hi)
            if w.txn > k:
                if n == 0:
                    w.fail("exchange %d was never started on the wires" % k)
                bad(w, k, n, "the device ended the exchange, but it had to repeat the order")
            rise = w.edges("GRIP")[-1][0]
            if n == 0:                          # the grace of each exchange does not count
                waited = min(ALL_WAITS, waited + max(0, rise - called - GRACE))
            if fall is not None and rise - fall < lo - GRACE:
                bad(w, k, n, "the pause was too short, GRIP rose %d ticks after it fell and the minimum is %d"
                    % (rise - fall, lo))
            w.log["begun"].append((k, n))
            fall = yield from one_attempt(w, k, n, txn, a, rise)
            w.log["falls"].append(fall)
            if n == len(script) - 1:
                w.log["over"] = k
                if w.done >= k:
                    w.fail("exchange %d: transact returned before the exchange was over on the wires" % k)
            yield from tidy(w, k, n, fall)
            lo, hi = a["pause"]


def guard(w):
    """No attempt may begin while no exchange is due."""
    while True:
        yield from w.edge("GRIP", "rise")
        over = w.log["over"]
        if w.txn <= over:
            if over < 0:
                w.fail("GRIP rose before the first exchange was asked for")
            w.fail("exchange %d: the device started another attempt although the exchange was over" % over)


def peers(w, txns):
    w.log.update(over=-1, falls=[], steps=set(), begun=[])
    prepare(w, txns)
    return [guard(w), pod(w, txns)]


# ---------------------------------------------------------------- the verdict on the whole run
def check(w, txns, replies):
    over = w.log["over"]
    if over < len(txns) - 1:
        if any(k == over + 1 for k, _ in w.log["begun"]):
            w.fail("exchange %d was never finished on the wires" % (over + 1))
        w.fail("exchange %d was never started on the wires" % (over + 1))

    falls = w.log["falls"]
    if len(w.edges("GRIP")) != 2 * len(falls) or w.level("GRIP"):
        w.fail("GRIP has more edges than the attempts need")
    for t, v in w.edges("NUDGE"):
        if t not in w.log["steps"] and not (v == 0 and any(f <= t <= f + CLEAR + GRACE for f in falls)):
            w.fail("at tick %d: NUDGE changed outside of any step" % t)
    for name in ("PA", "PB"):
        for t, v in w.drives[name]:
            if v is not None and not (w.level_at("GRIP", t) or w.level_at("GRIP", t + GRACE)
                                      or any(f <= t <= f + CLEAR + GRACE for f in falls)):
                w.fail("at tick %d: the device drove %s while GRIP was low" % (t, name))
        if w.dev[name] is not None:
            w.fail("%s was still driven by the device after the last exchange" % name)

    if len(replies) != len(txns):
        w.fail("there are %d return values for %d exchanges" % (len(replies), len(txns)))
    for k, (got, want) in enumerate(zip(replies, w.log["want"])):
        if not isinstance(got, dict) or set(got) != set(want):
            w.fail("exchange %d: the return value must be a dict with the keys result, tries, note and data" % k)
        for key in ("result", "tries", "note", "data"):
            if type(got[key]) is not type(want[key]) or got[key] != want[key]:
                w.fail("exchange %d (%s): '%s' in the return value is %r and should be %r"
                       % (k, txns[k]["kind"], key, got[key], want[key]))
