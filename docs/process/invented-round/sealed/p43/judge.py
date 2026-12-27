"""Judge for DOSELANE: plays the console, the device under test is the dosing head."""

WIRES = {"CK": "in", "L0": "bidir1", "L1": "bidir1", "RDY": "out", "ERR": "out"}
IDLE = {"CK": 0}
READY = "RDY"
MAX_TICKS = 1_000_000
TAIL = 3000

GRACE = 2
LANES = ("L0", "L1")
DOSE, GAUGE, LABEL = 1, 2, 6
GRANT, VALUE, ACK, REFUSE = 8, 9, 10, 14
QUIET = 1500            # from the last CK edge of an exchange to the next message

CASES = ("dose", "dose_all", "locked", "short", "gauge", "label", "unknown",
         "notice", "foreign", "garbled", "cut_early", "cut_late")


def tally(data, p=0xC3, q=0x5A):
    for n, b in enumerate(data, 1):
        p = (p + b) & 255
        p = ((p << 3) | (p >> 5)) & 255
        q = ((q ^ p) + n) & 255
    return [p, q]


def symbols(data):
    return [(b >> s) & 3 for b in data for s in (6, 4, 2, 0)]


def low_high(v):
    return [v & 255, v >> 8]


def hexed(data):
    return " ".join("%02X" % b for b in data)


def transactions(rng):
    return [{"unit": rng.randint(0, 14),
             "stock": rng.randint(300, 60000),
             "open": rng.randint(1, 254),
             "gauges": [rng.randint(0, 65535) for _ in range(4)]} for _ in CASES]


def any_kind(rng, dose_load):
    """A message of any kind, known or not, with a load that fits it."""
    kind = rng.choice((DOSE, GAUGE, LABEL, None))
    if kind == DOSE:
        return DOSE, dose_load
    if kind == GAUGE:
        return GAUGE, [rng.randint(0, 3)]
    if kind == LABEL:
        return LABEL, [rng.randint(0, 255) for _ in range(rng.randint(1, 8))]
    kind = rng.choice([n for n in range(16) if n not in (DOSE, GAUGE, LABEL)])
    return kind, [rng.randint(0, 255) for _ in range(rng.randint(0, 8))]


def plan(rng, txn, case):
    """What the console sends in this case and what must come of it."""
    unit, stock = txn["unit"], txn["stock"]
    tag = rng.randint(0, 15)
    is_open = [v for v in range(8) if txn["open"] >> v & 1]
    is_shut = [v for v in range(8) if not txn["open"] >> v & 1]
    valve = rng.choice(is_open)
    amount = rng.randint(1, stock - 1)
    to, kind, answer, stop = unit, DOSE, None, None
    event, out = None, []

    if case == "dose_all":
        amount = stock
    elif case == "locked":
        valve, amount = rng.choice(is_shut), rng.randint(1, 65535)
    elif case == "short":
        amount = rng.randint(stock + 1, 65535)
    body = [valve] + low_high(amount)

    if case in ("dose", "dose_all"):
        answer = (GRANT, low_high(stock - amount))
        event, out = "dose", [valve, amount, stock - amount]
    elif case in ("locked", "short"):
        reason = 1 if case == "locked" else 2
        answer = (REFUSE, [reason])
        event, out = "refused", [reason]
    elif case == "gauge":
        i = rng.randint(0, 3)
        kind, body = GAUGE, [i]
        answer = (VALUE, [i] + low_high(txn["gauges"][i]))
        event, out = "gauge", [i]
    elif case in ("label", "notice"):
        kind, body = LABEL, [rng.randint(0, 255) for _ in range(rng.randint(1, 8))]
        event, out = case, list(body)
        if case == "label":
            answer = (ACK, [])
        else:
            to = 15
    elif case == "unknown":
        kind = rng.choice([n for n in range(16) if n not in (DOSE, GAUGE, LABEL)])
        body = [rng.randint(0, 255) for _ in range(rng.randint(0, 8))]
        answer = (REFUSE, [3])
        event, out = "refused", [3]
    elif case in ("foreign", "garbled", "cut_early", "cut_late"):
        kind, body = any_kind(rng, body)
        other = rng.choice([u for u in range(15) if u != unit])
        to = other if case == "foreign" else rng.choice((unit, other, 15))
        if to == 15 and kind != LABEL:
            kind, body = LABEL, [rng.randint(0, 255) for _ in range(rng.randint(1, 8))]

    head = [to << 4 | kind, tag << 4 | len(body)] + body
    chk = tally(head)
    data = head + chk
    want = {"event": event, "tag": tag, "data": out}
    reply = None
    if answer:
        r = [unit << 4 | answer[0], tag << 4 | len(answer[1])] + answer[1]
        reply = r + tally(r, *chk)
    if case == "foreign":
        want = {"event": "foreign", "tag": None, "data": []}
    elif case == "garbled":
        data[rng.choice([0] + list(range(2, len(data))))] ^= rng.randint(1, 255)    # any byte but the count
        want = {"event": "garbled", "tag": None, "data": []}
    elif case in ("cut_early", "cut_late"):
        stop = rng.randint(1, 7) if case == "cut_early" else rng.randint(8, 4 * len(data) - 1)
        want = {"event": "cut", "tag": None, "data": [stop // 4]}
    return {"case": case, "data": data, "stop": stop, "reply": reply, "want": want}


def put(w, state):
    w.drive("L0", state & 1)
    w.drive("L1", state >> 1)


def send(w, x):
    syms = symbols(x["data"])
    if x["stop"]:
        syms = syms[:x["stop"]]
    state = (3 + syms[0] + 1) % 4
    put(w, state)
    yield from w.sleep(w.span(40, 80, 150))
    for i in range(len(syms)):
        w.drive("CK", 1)
        if i == 0:
            x["first"] = w.t + 1
        yield from w.sleep(w.span(50, 60, 80))
        w.drive("CK", 0)
        x["last"] = w.t + 1
        if i + 1 < len(syms):
            low = w.span(100, 150, 200) if i % 4 == 3 else w.span(50, 60, 80)
            hold = w.span(4, 10, 20)
            yield from w.sleep(hold)
            state = (state + syms[i + 1] + 1) % 4
            put(w, state)
            yield from w.sleep(low - hold)
    yield from w.sleep(w.span(20, 40, 60))
    w.release("L0")
    w.release("L1")
    yield from w.sleep(2)


def receive(w, k, x):
    limit = x["last"] + 480 + GRACE
    while w.level("L0") or w.level("L1"):
        if w.t >= limit:
            w.fail("exchange %d (%s): the head did not claim both lanes within 480 ticks after the message"
                   % (k, x["case"]))
        yield from w.change(LANES, limit - w.t)
    yield from w.sleep(w.span(100, 200, 300) - 1)       # a driven level is on the wire one tick later
    state, got = 0, []
    x["rises"] = []
    for _ in range(4 * len(x["reply"])):
        w.drive("CK", 1)
        x["rises"].append(w.t + 1)
        yield from w.sleep(w.span(60, 90, 120))
        new = 2 * w.level("L1") + w.level("L0")
        got.append((new - state - 1) % 4)
        state = new
        w.drive("CK", 0)
        x["end"] = w.t + 1
        yield from w.sleep(w.span(60, 90, 120))
    data = [got[i] << 6 | got[i + 1] << 4 | got[i + 2] << 2 | got[i + 3] for i in range(0, len(got), 4)]
    want = x["reply"]
    if data[:-2] != want[:-2]:
        w.fail("exchange %d (%s): wrong reply bytes %s, they should be %s"
               % (k, x["case"], hexed(data[:-2]), hexed(want[:-2])))
    if data[-2:] != want[-2:]:
        w.fail("exchange %d (%s): wrong check field %s in the reply, it should be %s"
               % (k, x["case"], hexed(data[-2:]), hexed(want[-2:])))
    yield from w.until(x["end"] + 120 + GRACE + 2)
    if any(w.drives[n][-1][1] is not None for n in LANES):
        w.fail("exchange %d (%s): the head did not let go of the lanes within 120 ticks after the last CK fall"
               % (k, x["case"]))


def lanes_ok(w, k, x, t1):
    """Everything the head drove on the lanes from the first CK rise of this exchange up to t1."""
    where = "exchange %d (%s): " % (k, x["case"])
    for n in LANES:
        ev = [e for e in w.drives[n][1:] if x["first"] <= e[0] < t1]
        if x["reply"] is None:
            if ev:
                w.fail(where + "the head drove %s, but this message must not be answered" % n)
            continue
        if len(ev) < 2:
            w.fail(where + "the head did not claim %s and let go of it again" % n)
        t, v = ev[0]
        if v != 0:
            w.fail(where + "the head must claim %s with level 0" % n)
        if not 120 - GRACE <= t - x["last"] <= 480 + GRACE:
            w.fail(where + "%s was claimed %d ticks after the message, allowed are 120 to 480" % (n, t - x["last"]))
        t, v = ev[-1]
        if v is not None or not 20 - GRACE <= t - x["end"] <= 120 + GRACE:
            w.fail(where + "the head must let go of %s once, 20 to 120 ticks after the last CK fall" % n)
        for t, v in ev[1:-1]:
            if v is None:
                w.fail(where + "the head let go of %s during its reply" % n)
            if not any(0 <= t - r <= 40 + GRACE for r in x["rises"]):
                w.fail(where + "%s changed in the reply at a time that is not within 40 ticks after a CK rise" % n)


def err_ok(w, k, x, t1):
    where = "exchange %d (%s): " % (k, x["case"])
    ev = w.edges("ERR", x["first"], t1)
    span = {"garbled": (120, 480), "cut_early": (600, 900), "cut_late": (600, 900)}.get(x["case"])
    if span is None:
        if ev:
            w.fail(where + "ERR must stay low")
        return
    if len(ev) != 2:
        w.fail(where + "ERR must give exactly one pulse, it had %d edges" % len(ev))
    delay, width = ev[0][0] - x["last"], ev[1][0] - ev[0][0]
    if not span[0] - GRACE <= delay <= span[1] + GRACE:
        w.fail(where + "ERR rose %d ticks after the last CK edge, allowed are %d to %d" % ((delay,) + span))
    if not 180 - GRACE <= width <= 300 + GRACE:
        w.fail(where + "the ERR pulse lasted %d ticks, allowed are 180 to 300" % width)


def ready_ok(w, k, x):
    where = "exchange %d (%s): " % (k, x["case"])
    ev = w.edges("RDY")
    if len(ev) < 2 * k + 2:
        w.fail(where + "RDY did not go low")
    t = ev[2 * k + 1][0] - x["first"]
    if t < 0:
        w.fail(where + "RDY went low before the first CK rise")
    if t > 400 + GRACE:
        w.fail(where + "RDY went low %d ticks after the first CK rise, allowed are 400" % t)


def console(w, txns):
    order = list(CASES)
    w.rng.shuffle(order)
    if order[-1].startswith("cut"):         # a message must follow every cut
        i = next(i for i, c in enumerate(order) if not c.startswith("cut"))
        order[i], order[-1] = order[-1], order[i]
    for k, txn in enumerate(txns):
        x = plan(w.rng, txn, order[k])
        yield from w.begun(k)
        yield from w.sleep(w.span(200, 600, 1500))
        yield from send(w, x)
        if x["reply"] is not None:
            yield from receive(w, k, x)
        yield from w.until(x.get("end", x["last"]) + QUIET)
        lanes_ok(w, k, x, w.t + 1)
        err_ok(w, k, x, w.t + 1)
        ready_ok(w, k, x)
        w.log["done"].append(x)


def ready_watch(w):
    n = 0
    while True:
        yield from w.edge("RDY", "rise")
        if w.txn < n:
            w.fail("RDY went high before transact was called for exchange %d" % n)
        n += 1


def peers(w, txns):
    w.log["done"] = []
    return [console(w, txns), ready_watch(w)]


def check(w, txns, replies):
    done = w.log["done"]
    if len(done) < len(txns):
        w.fail("exchange %d was not carried out to its end before transact returned" % len(done))
    for n in ("RDY", "ERR"):
        if w.trace[n][0][1] != 0:
            w.fail("%s must be low when the setup is over" % n)
    for n in LANES:
        if w.drives[n][0][1] is not None or any(t < done[0]["first"] for t, _ in w.drives[n][1:]):
            w.fail("the head drove %s before the first message" % n)
    if w.edges("ERR", 0, done[0]["first"]):
        w.fail("ERR changed before the first message")
    ready = w.edges("RDY")
    if len(ready) != 2 * len(txns):
        w.fail("RDY had %d edges in the run, it must rise and fall once for each exchange" % len(ready))
    for k, x in enumerate(done):
        t1 = done[k + 1]["first"] if k + 1 < len(done) else w.t + 1
        lanes_ok(w, k, x, t1)
        err_ok(w, k, x, t1)
        if k + 1 < len(done):
            over = x["last"]
            if x["reply"] is not None:
                over = max([t for t, _ in w.drives[n] if t < t1][-1] for n in LANES)
            elif w.edges("ERR", x["first"], t1):
                over = w.edges("ERR", x["first"], t1)[-1][0]
            if ready[2 * k + 2][0] < over - GRACE:
                w.fail("exchange %d (%s): RDY went high again before the exchange was over" % (k, x["case"]))
        if replies[k] != x["want"]:
            w.fail("exchange %d (%s): transact returned %r, it should be %r" % (k, x["case"], replies[k], x["want"]))
