"""Test of a TARN dosing head. The peer here is the controller."""

A = ("A0", "A1", "A2")
B = ("B0", "B1", "B2")
WIRES = {"A0": "in", "A1": "in", "A2": "in", "B0": "out", "B1": "out", "B2": "out", "RDY": "out"}
IDLE = {"A0": 0, "A1": 0, "A2": 0}
READY = "RDY"
MAX_TICKS = 1_200_000
TAIL = 3000

GRACE = 2
RING = (0b000, 0b001, 0b011, 0b010, 0b110, 0b111, 0b101, 0b100)     # bit i of the state is wire i
FENCE, OPEN, CLOSE = 5, 6, 7
CASES = ("survey", "gauge", "dose", "over", "dry", "label", "cut", "shape", "check_message", "check_field",
         "unknown", "form")
CUT, SHAPE, CHECK, UNKNOWN, FORM, OVER, DRY = range(1, 8)


# ---- what the user is told ----
def transactions(rng):
    out = []
    for _ in CASES:
        cap = rng.randint(2000, 60000)
        levels = [rng.randint(100, 65535) for _ in range(4)]
        levels[rng.randrange(4)] = rng.randint(50, cap - 1)         # so that "dry" is possible in every exchange
        out.append({"state": rng.randint(0, 255), "levels": levels, "cap": cap})
    return out


# ---- coding ----
def digits(data):
    return [(b >> s) & 3 for b in data for s in (6, 4, 2, 0)]


def check_digits(msg):
    d, r = 0, 0b1111
    for i, b in enumerate(msg):
        n = 3 * i % 8
        d ^= ((b >> n) | (b << (8 - n))) & 0xFF
        r ^= (bin(b).count("1") & 1) << (i % 4)
    return digits([d]) + [r >> 2, r & 3]


def frame(msg_digits, chk):
    return [OPEN] + [1 + x for x in msg_digits] + [FENCE] + [1 + x for x in chk] + [CLOSE]


def two(v):
    return [v >> 8, v & 0xFF]


def head(kind, well, tag):
    return kind << 5 | well << 3 | tag


# ---- the requests ----
def some_valid(rng):
    kind, well, tag = rng.randint(1, 4), rng.randrange(4), rng.randrange(8)
    if kind == 1:
        return [head(1, 0, tag)]
    msg = [head(kind, well, tag)]
    if kind == 3:
        msg += two(rng.randint(1, 65535)) + [rng.randint(1, 255)]
    if kind == 4:
        msg += [rng.randrange(256) for _ in range(rng.randint(1, 8))]
    return msg


def bad_shape(rng):
    msg = some_valid(rng)
    ds, cs = digits(msg), check_digits(msg)
    good = frame(ds, cs)
    v = rng.randrange(10)
    if v == 0:
        ds.pop(rng.randrange(len(ds)))
    elif v == 1:
        ds.insert(rng.randint(0, len(ds)), rng.randrange(4))
    elif v == 2:
        cs.pop()
    elif v == 3:
        cs.append(rng.randrange(4))
    elif v == 4:
        good.remove(FENCE)
        return good
    elif v == 5:
        good.insert(rng.randint(1, len(ds)), FENCE)
        return good
    elif v == 6:
        good.insert(rng.randint(1, len(good) - 1), OPEN)
        return good
    elif v == 7:
        good[0] = rng.randint(1, 5)
        return good
    elif v == 8:
        msg = [head(4, 0, 1)] + [rng.randrange(256) for _ in range(10)]
        ds, cs = digits(msg), check_digits(msg)
    else:
        ds, cs = [], check_digits([])
    return frame(ds, cs)


def bad_form(rng, tag):
    well, some = rng.randrange(4), lambda n: [rng.randint(1, 255) for _ in range(n)]
    return rng.choice([
        [head(1, rng.randint(1, 3), tag)],
        [head(1, 0, tag)] + some(1),
        [head(2, well, tag)] + some(rng.randint(1, 3)),
        [head(3, well, tag)] + some(2),
        [head(3, well, tag)] + some(4),
        [head(3, well, tag)] + some(2) + [0],
        [head(3, well, tag), 0, 0] + some(1),
        [head(4, well, tag)],
        [head(4, well, tag)] + some(9),
    ])


def plan(rng, case, txn):
    """Returns (advances to send, reply message or None, return value of transact)."""
    tag, well = rng.randrange(8), rng.randrange(4)
    levels, cap = txn["levels"], txn["cap"]

    def fault(reason, t=0):
        return [0xE0 | t, reason], {"result": "fault", "reason": reason}

    if case == "cut":
        msg = some_valid(rng)
        steps = frame(digits(msg), check_digits(msg))
        return (steps[:rng.randint(1, len(steps) - 1)],) + fault(CUT)
    if case == "shape":
        return (bad_shape(rng),) + fault(SHAPE)
    if case in ("check_message", "check_field"):
        msg = some_valid(rng)
        ds, cs = digits(msg), check_digits(msg)
        if case == "check_field":
            cs[rng.randint(4, 5) if rng.random() < 0.7 else rng.randrange(4)] ^= rng.randint(1, 3)
        else:                                                       # one digit, or two neighbours, as after a slip
            i = rng.randrange(len(ds) - 1)
            ds[i] ^= rng.randint(1, 3)
            if rng.random() < 0.6:
                ds[i + 1] ^= rng.randint(1, 3)
        return (frame(ds, cs),) + fault(CHECK)

    if case == "unknown":
        msg = [head(rng.choice((0, 5, 6, 7)), well, tag)] + [rng.randrange(256) for _ in range(rng.randint(0, 4))]
        reply, value = fault(UNKNOWN, tag)
    elif case == "form":
        msg = bad_form(rng, tag)
        reply, value = fault(FORM, tag)
    elif case == "survey":
        msg = [head(1, 0, tag)]
        reply = msg + [txn["state"]] + [b for v in levels for b in two(v)]
        value = {"result": "survey", "tag": tag}
    elif case == "gauge":
        msg = [head(2, well, tag)]
        reply = msg + two(levels[well])
        value = {"result": "gauge", "tag": tag, "well": well}
    elif case == "label":
        text = [rng.randrange(256) for _ in range(rng.randint(1, 8))]
        msg, reply = [head(4, well, tag)] + text, None
        value = {"result": "label", "tag": tag, "well": well, "text": text}
    else:
        edge = rng.random() < 0.4                                   # exactly at the limit
        if case == "dose":
            top = min(cap, levels[well])
            amount = top if edge else rng.randint(1, top)
        elif case == "over":
            amount = cap + 1 if edge else rng.randint(cap + 1, 65535)
        else:
            well = rng.choice([i for i in range(4) if levels[i] < cap])
            amount = levels[well] + 1 if edge else rng.randint(levels[well] + 1, cap)
        rate = rng.randint(1, 255)
        msg = [head(3, well, tag)] + two(amount) + [rate]
        value = {"tag": tag, "well": well, "amount": amount, "rate": rate}
        if case == "dose":
            value["result"] = "dose"
            reply = [msg[0]] + two(levels[well] - amount)
        else:
            value["result"], value["reason"] = "refused", OVER if case == "over" else DRY
            reply = [0xE0 | tag, value["reason"]] + two(min(cap, levels[well]))
    return frame(digits(msg), check_digits(msg)), reply, value


# ---- the wires ----
def move(w, state):
    """Bring the A wires to a state, one wire after the other within the allowed spread."""
    names = [n for i, n in enumerate(A) if w.peer[n] != (state >> i) & 1]
    w.rng.shuffle(names)
    t0 = w.t
    offsets = [0] + sorted(w.span(0, 2, 4) for _ in names[1:])
    for n, off in zip(names, offsets):
        yield from w.until(t0 + off)
        w.drive(n, 1 - w.peer[n])


def b_edges(w, t0, t1=1 << 60):
    return sorted((t, n, v) for n in B for t, v in w.edges(n, t0, t1))


def read_reply(w, k, start, expect):
    """Examine the reply to exchange k, which is complete on the B wires."""
    def bad(text):
        w.fail("exchange %d: %s" % (k, text))

    ev, steps, state, i = b_edges(w, start), [], 0, 0
    while i < len(ev):
        first, seen = ev[i][0], set()
        while i < len(ev) and ev[i][0] <= first + 8 + GRACE:
            n = B.index(ev[i][1])
            if n in seen:
                bad("wire %s changed twice within one step of the reply" % B[n])
            seen.add(n)
            state ^= 1 << n
            i += 1
        steps.append((first, RING.index(state)))

    pos, last, marks, parts, closed = 0, None, 0, [[], []], None
    for j, (t, p) in enumerate(steps):
        adv, pos = (p - pos) % 8, p
        if last is not None and not 48 - GRACE <= t - last <= 72 + GRACE:
            bad("a step of the reply is %d ticks long, allowed are 48 to 72" % (t - last))
        last = t
        if (adv == OPEN) != (j == 0):
            bad("the reply must begin with OPEN and have no other OPEN")
        if adv == CLOSE:
            closed = j
            break
        if adv == FENCE:
            marks += 1
            if marks > 1:
                bad("the reply has more than one FENCE")
        elif adv < FENCE:
            parts[marks].append(adv - 1)
    if closed is None:
        bad("the reply has no CLOSE")
    if not marks:
        bad("the reply has no FENCE")

    rest = steps[closed + 1:]
    if pos and not rest:
        bad("the B wires did not return to rest after the reply")
    if pos:
        t, p = rest.pop(0)
        if p:
            bad("the B wires did not go to rest in one move after CLOSE")
        if not 100 - GRACE <= t - last <= 140 + GRACE:
            bad("the B wires went to rest %d ticks after CLOSE, allowed are 100 to 140" % (t - last))
    if rest:
        bad("the B wires moved again after the end of the reply")

    if parts[0] != digits(expect):
        bad("the reply has wrong message bytes for this request")
    if parts[1] != check_digits(expect):
        bad("the reply has wrong check digits")


def controller(w, txns):
    order = list(CASES)
    w.rng.shuffle(order)
    log = w.log
    for k, txn in enumerate(txns):
        steps, reply, value = plan(w.rng, order[k], txn)
        yield from w.begun(k)
        yield from w.sleep(w.span(200, 600, 2000))
        start = w.t + 1                                             # a driven level is on the wire one tick later
        log["start"].append(start)
        pos = 0
        for j, adv in enumerate(steps):
            t0 = w.t
            pos = (pos + adv) % 8
            yield from move(w, RING[pos])
            if j < len(steps) - 1:
                yield from w.until(t0 + w.span(56, 64, 80))
        end = w.t + 1
        if steps[-1] != CLOSE:
            end += 200
        yield from w.until(end)
        if b_edges(w, start):
            w.fail("exchange %d: the B wires moved before the end of the request" % k)

        if reply is None:
            if (yield from w.change(B, w.span(200, 300, 399))) is not None:
                w.fail("exchange %d: a valid LABEL must not be answered, but the B wires moved" % k)
        else:
            if (yield from w.change(B, end + 150 + GRACE - w.t)) is None:
                w.fail("exchange %d: the reply did not start within 150 ticks after the end of the request" % k)
            if w.t < end + 40 - GRACE:
                w.fail("exchange %d: the reply started %d ticks after the end of the request, at least 40 are required"
                       % (k, w.t - end))
            quiet = w.span(200, 300, 399)
            while (yield from w.change(B, quiet)) is not None:
                if w.t > end + 8000:
                    w.fail("exchange %d: the reply does not end" % k)
            read_reply(w, k, start, reply)
        if len(log["falls"]) <= k:
            w.fail("exchange %d: RDY did not go low within 200 ticks after the request began" % k)
        log["end"].append(w.t)
        log["want"].append(value)
        if pos:
            yield from move(w, 0)


def ready_watch(w):
    log, n = w.log, 0
    for name in B + ("RDY",):
        if w.level(name):
            w.fail("before exchange 0: %s is not at its idle level 0 after setup" % name)
    while True:
        yield from w.edge("RDY", "rise")
        if w.txn < n:
            w.fail("exchange %d: RDY went high before transact was called for it" % n)
        if any(w.level(x) for x in A + B):
            w.fail("exchange %d: RDY went high while the A or B wires were not at rest" % n)
        log["rises"].append(w.t)
        t = yield from w.edge("RDY", "fall")
        if len(log["start"]) <= n or t < log["start"][n]:
            w.fail("exchange %d: RDY went low before the request began" % n)
        if t > log["start"][n] + 200 + GRACE:
            w.fail("exchange %d: RDY went low %d ticks after the request began, at most 200 are allowed"
                   % (n, t - log["start"][n]))
        log["falls"].append(t)
        n += 1


def peers(w, txns):
    w.log.update(start=[], end=[], want=[], rises=[], falls=[])
    return [ready_watch(w), controller(w, txns)]


def check(w, txns, replies):
    log = w.log
    k = len(log["end"])
    if k < len(txns):
        if len(log["rises"]) <= k:
            w.fail("exchange %d: RDY never went high for it" % k)
        w.fail("exchange %d: transact returned before the exchange was over" % k)
    begin = 0
    for k in range(len(txns) + 1):
        stop = log["start"][k] if k < len(txns) else 1 << 60
        if b_edges(w, begin, stop):
            where = "before exchange %d" % k if k < len(txns) else "after exchange %d" % (k - 1)
            w.fail("%s: the B wires moved outside a reply" % where)
        if k < len(txns):
            begin = log["end"][k] + 1
    if len(log["rises"]) > len(txns):
        w.fail("after exchange %d: RDY went high again without a further exchange" % (len(txns) - 1))
    if len(replies) != len(txns):
        w.fail("exchange %d: transact returned nothing for it" % len(replies))
    for k, (got, want) in enumerate(zip(replies, log["want"])):
        if got != want:
            w.fail("exchange %d: transact returned a wrong value for a request of the case '%s': %.150r"
                   % (k, want["result"], got))
