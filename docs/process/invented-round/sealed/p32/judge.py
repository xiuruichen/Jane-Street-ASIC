"""Test of a STILE device (see sheet.md). The test plays the meter, which sends."""

WIRES = {"ASK": "in", "L0": "in", "L1": "in", "L2": "in", "GOT": "out", "SLIP": "out", "RDY": "out"}
IDLE = {"ASK": 0, "L0": 0, "L1": 0, "L2": 0}
READY = "RDY"
MAX_TICKS = 1_200_000
TAIL = 4000

COUNT = 12              # exchanges in a run
GRACE = 2
GIVE_UP = 20_000        # ticks without an answer after which the device counts as dead


def transactions(rng):
    # the smallest patience is always below the longest wait for the first step (see meter)
    values = [rng.randint(2500, 2600)] + rng.sample(range(2601, 8001), COUNT - 1)
    rng.shuffle(values)
    return [{"patience": p} for p in values]


# ---- messages ----
def check_field(body):
    m = len(body)
    total = sum(b * (7 * i + 4) for i, b in enumerate(body, 1)) + 211 * m
    return 64006 - total % 64007


def frame(msg):
    body = [msg["kind"] << 5 | msg["serial"], msg["source"]] + msg["load"]
    c = check_field(body)
    return body + [c & 255, c >> 8]


def steps_of(data):
    """The numbers on the lanes, one for each step."""
    values = []
    for i, b in enumerate(data):
        end = 4 if i == len(data) - 1 else 0
        values += [b & 7, b >> 3 & 7, end | b >> 6]
    if len(values) % 2:
        values.append(0)
    return [7 - v if i % 2 else v for i, v in enumerate(values)]


def message(rng, spec, serial, source):
    """A message with random contents, and what the user has to get as its value.

    spec: (kind, size); size counts readings for kind 1 and LOAD bytes for the other kinds."""
    kind, size = spec
    if kind == 0:
        load, value = [], None
    elif kind == 1:                 # always a negative reading, and a positive one if there are several
        value = [rng.randint(-32768, -1), rng.randint(0, 32767)] + [rng.randint(-32768, 32767) for _ in range(8)]
        value = value[:size]
        rng.shuffle(value)
        load = [x for v in value for x in (v & 255, v >> 8 & 255)]
    elif kind == 2:
        load = [rng.randint(32, 126) for _ in range(size)]
        value = "".join(map(chr, load))
    elif kind == 3:                 # a voltage that would be negative if it were taken as signed
        volts, restarts = rng.randint(32768, 65535), rng.randint(0, 255)
        load, value = [volts & 255, volts >> 8, restarts], [volts, restarts]
    else:
        load = [rng.randint(0, 255) for _ in range(size)]
        value = list(load)
    return {"kind": kind, "serial": serial, "source": source, "load": load, "value": value}


def damage_high(rng, data):
    """Only the high byte of CHECK is wrong."""
    return data[:-1] + [data[-1] ^ rng.randint(1, 255)]


def damage_low(rng, data):
    """One byte changed or two neighbours swapped, so that CHECK is wrong in its low byte only."""
    while True:
        bad = list(data)
        if rng.random() < 0.5:
            bad[rng.randrange(len(bad) - 1)] ^= rng.randint(1, 255)
        else:
            i = rng.randrange(len(bad) - 3)
            bad[i], bad[i + 1] = bad[i + 1], bad[i]
        right = check_field(bad[:-2])
        if right >> 8 == bad[-1] and right & 255 != bad[-2]:
            return bad


def make_plan(rng):
    """All exchanges of a run: list of dicts with lanes (one number per step sent), broken, want."""
    r1, r2 = rng.sample(range(4, 8), 2)
    specs = [(0, 0), (1, 1), (1, 10), (2, rng.randint(1, 20)), (3, 3), (r1, 0), (r2, 20)]
    while True:                     # a repeat always has another kind than the message it repeats
        rng.shuffle(specs)
        if specs[0][0] != specs[1][0] and specs[3][0] != specs[4][0]:
            break
    sa, sm, sf, sl, sd = rng.sample(range(32), 5)
    home, other, third, fourth = rng.sample(range(256), 4)
    a1 = message(rng, specs[0], sa, home)
    a2 = message(rng, specs[1], sa, home)
    b = message(rng, specs[2], sa, other)           # same serial, other source
    a3 = message(rng, specs[3], sa, home)
    a4 = message(rng, specs[4], sa, home)
    m = message(rng, specs[5], sm, home)            # same source, other serial
    f = message(rng, specs[6], sf, home)
    lost = message(rng, rng.choice(((3, 3), (2, rng.randrange(1, 20, 2)))), sl, third)      # odd number of bytes
    hurt = message(rng, (2, rng.randint(1, 20)), sd, fourth)
    groups = [
        [("good", a1), ("landing", lost), ("good", a2), ("good", b), ("good", a3), ("high", hurt), ("good", a4)],
        [("even", m), ("odd", m), ("good", m)],
        [("low", f), ("good", f)],
    ]
    rng.shuffle(groups)
    plan, last = [], None
    for case, msg in [e for g in groups for e in g]:
        data = frame(msg)
        if case == "high":
            data = damage_high(rng, data)
        elif case == "low":
            data = damage_low(rng, data)
        lanes = steps_of(data)
        broken = case in ("odd", "even", "landing")
        if broken:
            if case == "landing":                   # everything but the landing step
                n = len(lanes) - 1
            else:
                n = rng.randrange(1 if case == "odd" else 2, len(lanes) - 1, 2)
            lanes = lanes[:n]
            want = {"status": "broken", "steps": n}
        elif case in ("high", "low"):
            want = {"status": "damaged", "bytes": len(data)}
        else:
            me = (msg["source"], msg["serial"])
            want = {"status": "repeat" if me == last else "ok", "kind": msg["kind"], "serial": msg["serial"],
                    "source": msg["source"], "value": msg["value"]}
            last = me
        plan.append({"lanes": lanes, "broken": broken, "want": want})
    return plan


# ---- the meter ----
def set_lanes(w, number):
    for i in range(3):
        w.drive("L%d" % i, number >> i & 1)


def quiet(w, k, ticks):
    """Let time pass in which the device must leave GOT and SLIP alone."""
    name = yield from w.change(("GOT", "SLIP"), ticks)
    if name == "GOT":
        w.fail("exchange %d: GOT changed although no step was asked for" % k)
    if name == "SLIP":
        w.fail("exchange %d: SLIP changed although the message was not broken off" % k)
    not_returned(w, k)


def not_returned(w, k):
    if w.done >= k:
        w.fail("exchange %d: transact returned before the exchange was over" % k)


def meter(w, txns, plan):
    log = w.log["exchanges"]
    shortest = min(txn["patience"] for txn in txns)
    for k, (txn, job) in enumerate(zip(txns, plan)):
        lanes = job["lanes"]
        slow = w.rng.sample(range(len(lanes)), min(2, len(lanes)))
        # once in a run the first step comes as late as the sheet allows, which is later than the patience
        late = txn["patience"] == shortest
        if late:
            slow = [0] + slow[:1]
        yield from w.begun(k)
        yield from quiet(w, k, 2000 if late else w.span(100, 400, 2000))
        rec = {}
        log.append(rec)
        for s, number in enumerate(lanes):
            if s:
                yield from quiet(w, k, w.span(10, 60, 200))
            set_lanes(w, number)
            if late and s == 0:
                lead = 1300
            else:
                lead = w.span(300, 800, 1300) if s in slow else w.span(30, 60, 100)
            yield from quiet(w, k, lead)
            if s == 0:
                if w.level("RDY") != 1:
                    w.fail("exchange %d: RDY went low before the first ASK edge" % k)
                rec["start"] = w.t + 1
            w.drive("ASK", 1 - s % 2)
            name = yield from w.change(("GOT", "SLIP"), GIVE_UP)
            if name is None:
                w.fail("exchange %d: no GOT edge within %d ticks after the ASK edge of step %d" % (k, GIVE_UP, s + 1))
            if name == "SLIP":
                w.fail("exchange %d: SLIP changed although the message was not broken off" % k)
            rec["last_got"] = w.t
        if not job["broken"]:
            rec["over"] = w.t
            yield from w.sleep(w.span(10, 60, 200))
            set_lanes(w, 0)
        else:
            t = yield from w.edge("SLIP", "rise", txn["patience"] + GIVE_UP)
            if t is None:
                w.fail("exchange %d: SLIP did not rise after the message was broken off" % k)
            not_returned(w, k)
            t = yield from w.wait("SLIP", 0, GIVE_UP)
            if t is None:
                w.fail("exchange %d: SLIP did not fall again" % k)
            rec["over"] = t
            yield from w.sleep(w.span(200, 500, 1000))
            if w.level("GOT") != 0:
                w.fail("exchange %d: GOT was not set to 0 while SLIP was high" % k)
            set_lanes(w, 0)
            if w.level("ASK"):
                yield from w.sleep(w.span(20, 50, 100))
                not_returned(w, k)              # ASK is still 1
                rec["over"] = w.t + 1
                w.drive("ASK", 0)
        rec["done"] = True


def calls(w, count):
    """Notes when the user has asked for each exchange."""
    for k in range(count):
        while w.txn < k:
            yield ("c", ("*",), None)
        w.log["called"].append(w.t)


def peers(w, txns):
    plan = make_plan(w.rng)
    w.log["plan"], w.log["exchanges"], w.log["called"] = plan, [], []
    return [calls(w, len(txns)), meter(w, txns, plan)]


# ---- the verdict ----
def same(a, b):
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(same(a[x], b[x]) for x in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(map(same, a, b))
    return a == b


def check(w, txns, replies):
    plan, log, called = w.log["plan"], w.log["exchanges"], w.log["called"]
    for name in ("GOT", "SLIP", "RDY"):
        if w.trace[name][0][1] != 0:
            w.fail("before exchange 0: %s was not at its idle level 0 after the setup" % name)
    for k in range(len(txns)):
        if k >= len(log) or not log[k].get("done"):
            w.fail("exchange %d: it was not carried out to its end on the wires" % k)

    starts = [r["start"] for r in log] + [1 << 60]
    for name in ("GOT", "SLIP"):
        if w.edges(name, 0, starts[0]):
            w.fail("exchange 0: %s changed before the first ASK edge" % name)

    rises = [t for t, v in w.edges("RDY") if v]
    falls = [t for t, v in w.edges("RDY") if not v]
    for k in range(len(txns)):
        if k >= len(rises) or rises[k] > starts[k]:
            w.fail("exchange %d: RDY was not raised for this exchange" % k)
        if rises[k] < called[k] - GRACE:
            w.fail("exchange %d: RDY rose before transact was called for it" % k)
        if k and rises[k] < log[k - 1]["over"] - GRACE:
            w.fail("exchange %d: RDY rose before the exchange before was over" % k)
        if k >= len(falls) or falls[k] > starts[k] + 400 + GRACE:
            w.fail("exchange %d: RDY fell later than 400 ticks after the first ASK edge" % k)
        if falls[k] < starts[k]:
            w.fail("exchange %d: RDY went low before the first ASK edge" % k)
    if len(rises) > len(txns) or len(falls) > len(txns):
        w.fail("exchange %d: RDY changed again after the last exchange" % (len(txns) - 1))

    for k, (txn, job, rec) in enumerate(zip(txns, plan, log)):
        steps = len(job["lanes"])
        got = w.edges("GOT", starts[k], starts[k + 1])
        slip = w.edges("SLIP", starts[k], starts[k + 1])
        extra = got[steps:]
        if not job["broken"]:
            if extra:
                w.fail("exchange %d: GOT changed again after the last step" % k)
            if slip:
                w.fail("exchange %d: SLIP changed although the message was complete" % k)
        else:
            if len(slip) != 2:
                w.fail("exchange %d: SLIP must give exactly one pulse after a broken-off message" % k)
            up, down = slip[0][0], slip[1][0]
            wait, patience = up - rec["last_got"], txn["patience"]
            if not patience - 100 - GRACE <= wait <= patience + 200 + GRACE:
                w.fail("exchange %d: SLIP rose %d ticks after the last GOT edge, allowed are %d to %d"
                       % (k, wait, patience - 100, patience + 200))
            if not 200 - GRACE <= down - up <= 400 + GRACE:
                w.fail("exchange %d: SLIP stayed high for %d ticks, allowed are 200 to 400" % (k, down - up))
            if len(extra) != steps % 2:
                w.fail("exchange %d: GOT changed %d times after the last step of the broken-off message, expected %d"
                       % (k, len(extra), steps % 2))
            if extra and not up - GRACE <= extra[0][0] <= down + GRACE:
                w.fail("exchange %d: GOT was not set to 0 while SLIP was high" % k)

    for k, job in enumerate(plan):
        if k >= len(replies) or not same(replies[k], job["want"]):
            w.fail("exchange %d: transact returned %r, expected %r"
                   % (k, replies[k] if k < len(replies) else None, job["want"]))
