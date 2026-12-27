"""Carousel Link: the filling station (peer) and the verdict on a dosing head (device)."""

WIRES = {"LINE": "bidir1", "READY": "out"}
IDLE = {}
READY = "READY"
MAX_TICKS = 1_200_000
TAIL = 3000

COUNT = 12
GRACE = 2
WIDTHS = ((50, 60, 70), (90, 100, 110), (130, 140, 150))    # S, M, L
FIRST_START = 11000


def transactions(rng):
    return [{"head": rng.randint(0, 14),
             "gauges": [rng.randint(0, 65535) for _ in range(4)],
             "valves": rng.randint(1, 8),
             "limit": rng.randint(1000, 60000)} for _ in range(COUNT)]


# ---- coding ----
def check_value(body, start):
    s = start + sum((37 + 22 * i) * b for i, b in enumerate(body))
    return 65535 - s % 65536


def framed(body, start):
    c = check_value(body, start)
    return list(body) + [c & 255, c >> 8]


def classes(data):
    """Width classes (0, 1, 2 for S, M, L) of all intervals of a message."""
    out = [2, 2]
    for byte in data:
        for i in range(7, -1, -1):
            out.append((out[-1] + 1 + (byte >> i & 1)) % 3)
    return out + [out[-1]]


# ---- what the peer sends ----
def plan(rng):
    blocks = [["broken_high", "read"], ["broken_low", "dose_limit"], ["damaged"], ["over"], ["no_such"],
              ["notice"], ["other"], ["unknown"], ["length"]]
    rng.shuffle(blocks)
    return [c for b in blocks for c in b] + ["dose"]


def noise(rng, n):
    return [rng.randint(0, 255) for _ in range(n)]


def make_body(case, txn, rng):
    head, tag = txn["head"], rng.randint(0, 255)

    def body(h, kind, data):
        return [16 * h + kind, tag] + data

    def dose(valve, amount, h=head):
        return body(h, 2, [valve, amount & 255, amount >> 8])

    def good_valve():
        return rng.choice([0, txn["valves"] - 1, rng.randint(0, txn["valves"] - 1)])

    def unknown_kind():
        return rng.choice([0] + list(range(4, 16)))

    def any_kind(h):
        """A message that the device would have to carry out or answer if it were its own, or a notice."""
        kind = rng.choice([1, 2, 3, unknown_kind()])
        if kind == 1:
            return body(h, 1, [rng.randint(0, 3)])
        if kind == 2:
            return dose(good_valve(), rng.randint(0, txn["limit"]), h)
        return body(h, kind, noise(rng, rng.randint(1 if kind == 3 else 0, 6)))

    if case in ("broken_high", "broken_low", "damaged"):
        case = rng.choice(["read", "dose"])
    if case == "read":
        return body(head, 1, [rng.randint(0, 3)])
    if case == "dose":
        return dose(good_valve(), rng.choice([0, rng.randint(0, txn["limit"]), rng.randint(0, txn["limit"])]))
    if case == "dose_limit":                        # exactly the largest amount allowed, in every run
        return dose(good_valve(), txn["limit"])
    if case == "over":
        return dose(good_valve(), rng.choice([txn["limit"] + 1, rng.randint(txn["limit"] + 1, 65535)]))
    if case == "no_such":
        if rng.randint(0, 1):
            return body(head, 1, [rng.choice([4, rng.randint(4, 255)])])
        valve = rng.choice([txn["valves"], txn["valves"], rng.randint(txn["valves"], 255)])
        return dose(valve, rng.randint(0, 65535))
    if case == "notice":
        if rng.randint(0, 2) == 0:
            return body(head, 3, noise(rng, rng.randint(1, 6)))
        return any_kind(15)
    if case == "other":
        return any_kind(rng.choice([h for h in range(15) if h != head]))
    if case == "unknown":
        return body(head, unknown_kind(), noise(rng, rng.randint(0, 6)))
    assert case == "length"
    if rng.randint(0, 1):
        return body(head, 1, noise(rng, rng.choice([0, 2, 3, 4, 5, 6])))
    return body(head, 2, noise(rng, rng.choice([0, 1, 2, 4, 5, 6])))


def spoil(frame, rng):
    """One wrong byte, or two different neighbours before CHECK exchanged."""
    out = list(frame)
    pairs = [i for i in range(len(out) - 3) if out[i] != out[i + 1]]
    if pairs and rng.randint(0, 1):
        i = rng.choice(pairs)
        out[i], out[i + 1] = out[i + 1], out[i]
    else:
        out[rng.randrange(len(out))] ^= rng.randint(1, 255)
    return out


def verdict(case, txn, body):
    """(expected return value, expected reply bytes before CHECK or None)"""
    if case in ("broken_high", "broken_low", "damaged"):
        return {"status": case.split("_")[0], "kind": None, "tag": None, "data": [], "answer": None}, None
    head, kind, tag, data = body[0] >> 4, body[0] & 15, body[1], body[2:]
    result = {"status": "answered", "kind": kind, "tag": tag, "data": data, "answer": None}
    if head == 15:
        result["status"] = "noted"
        return result, None
    if head != txn["head"]:
        result["status"] = "other"
        return result, None
    if kind == 3:
        result["status"] = "noted"
        return result, None
    value = None
    if kind not in (1, 2):
        code = 1
    elif len(data) != (1 if kind == 1 else 3):
        code = 4
    elif data[0] >= (4 if kind == 1 else txn["valves"]):
        code = 2
    elif kind == 1:
        code, value = 0, txn["gauges"][data[0]]
    else:
        amount = data[1] + 256 * data[2]
        code, value = (3, None) if amount > txn["limit"] else (0, txn["limit"] - amount)
    result["answer"] = code
    return result, [16 * head + code, tag] + ([] if value is None else [value & 255, value >> 8])


# ---- the peer on the wire ----
def send(w, cls, stop):
    """Sends all intervals, or stops inside interval number ``stop``. Returns the tick of the last edge."""
    level = 0
    w.drive("LINE", 0)
    last = w.t + 1
    for i, c in enumerate(cls):
        if i == stop:
            if level:
                yield from w.sleep(w.span(20, 40, 60))
            else:
                yield from w.sleep(w.span(300, 400, 600))
            w.release("LINE")
            return last
        yield from w.sleep(w.span(*WIDTHS[c]))
        level ^= 1
        w.drive("LINE", level)
        last = w.t + 1
    yield from w.sleep(w.span(20, 40, 60))
    w.release("LINE")
    return last


def receive(w, k, first):
    """Reads the reply that began at tick ``first``. Returns (bytes, tick of the last edge)."""
    prev, before, bits, i = first, None, [], 0
    while True:
        t = yield from w.edge("LINE", "any", 240)
        if t is None:
            w.fail(f"exchange {k}: the reply stopped after {i} intervals, without a closing mark")
        width = t - prev
        prev = t
        c = next((n for n, (lo, _, hi) in enumerate(WIDTHS) if lo - GRACE <= width <= hi + GRACE), None)
        if c is None:
            w.fail(f"exchange {k}: reply interval {i} lasted {width} ticks, which is outside the limits of S, M and L")
        if i < 2:
            if c != 2:
                w.fail(f"exchange {k}: the reply does not begin with the opening mark L L")
        elif c == before:
            break
        else:
            bits.append((c - before) % 3 - 1)
            if len(bits) > 80:
                w.fail(f"exchange {k}: the reply is too long and has no closing mark")
        before = c
        i += 1
    if len(bits) % 8:
        w.fail(f"exchange {k}: the reply was closed after {len(bits)} bits, which is not a multiple of 8")
    data = [int("".join(map(str, bits[n:n + 8])), 2) for n in range(0, len(bits), 8)]
    return data, prev


def compare(w, k, got, want):
    show = lambda b: " ".join("%02X" % x for x in b) or "nothing"
    if got == want:
        return
    if len(got) != len(want):
        w.fail(f"exchange {k}: wrong reply bytes: length is {len(got)} bytes instead of {len(want)}")
    if got[:-2] != want[:-2]:
        w.fail(f"exchange {k}: wrong reply bytes: contents before CHECK are {show(got[:-2])} "
               f"instead of {show(want[:-2])}")
    w.fail(f"exchange {k}: wrong reply bytes: check field is {show(got[-2:])} instead of {show(want[-2:])}")


def station(w, txns):
    cases = plan(w.rng)
    for k, txn in enumerate(txns):
        yield from w.begun(k)
        case = cases[k]
        body = make_body(case, txn, w.rng)
        frame = framed(body, FIRST_START)
        result, reply = verdict(case, txn, body)
        cls = classes(spoil(frame, w.rng) if case == "damaged" else frame)
        stop = None
        if case == "broken_high":
            stop = w.rng.randrange(1, len(cls), 2)
        elif case == "broken_low":
            stop = w.rng.randrange(0, len(cls), 2)
        yield from w.sleep(w.span(200, 600, 1500))
        if w.level("READY") != 1:
            w.fail(f"exchange {k}: READY went low before the first edge of the message")
        log = w.log[k] = {"start": w.t + 1, "result": result, "window": None}
        last = yield from send(w, cls, stop)

        if reply is None:
            if (yield from w.edge("LINE", "fall", 1200)) is not None:
                w.fail(f"exchange {k}: the device drove LINE after a message that must not be answered "
                       f"(status {result['status']})")
            continue

        first = yield from w.edge("LINE", "fall", last + 480 + GRACE - w.t)
        if first is None:
            w.fail(f"exchange {k}: no reply began within 480 ticks after the last edge of the message")
        if first < last + 120 - GRACE:
            w.fail(f"exchange {k}: the reply began {first - last} ticks after the message, earlier than 120")
        got, end = yield from receive(w, k, first)
        compare(w, k, got, framed(reply, check_value(body, FIRST_START)))
        yield from w.until(end + 60 + GRACE + 1)
        extra = w.edges("LINE", end + 1)
        if extra:
            w.fail(f"exchange {k}: LINE changed again {extra[0][0] - end} ticks after the closing mark of the reply, "
                   f"but it must stay high")
        drives = [e for e in w.drives["LINE"] if e[0] >= log["start"]]
        begin = drives[0][0]
        if begin < last + 100 - GRACE:
            w.fail(f"exchange {k}: the device drove LINE {begin - last} ticks after the message, earlier than 100")
        gone = [t for t, d in drives if d is None and t >= first]
        if not gone:
            w.fail(f"exchange {k}: the device did not let go of LINE within 60 ticks after its last edge")
        if gone[0] < end:
            w.fail(f"exchange {k}: the device stopped driving LINE in the middle of its reply")
        if gone[0] < end + 20 - GRACE:
            w.fail(f"exchange {k}: the device let go of LINE {gone[0] - end} ticks after its last edge, "
                   f"earlier than 20")
        if gone[0] > end + 60 + GRACE:
            w.fail(f"exchange {k}: the device did not let go of LINE within 60 ticks after its last edge")
        log["window"] = (begin, gone[0])


def ready_watch(w):
    k = 0
    while True:
        yield from w.edge("READY", "rise")
        if w.txn < k:
            w.fail(f"exchange {k}: READY went high before transact was called for this exchange")
        if w.level("LINE") != 1 or w.dev["LINE"] is not None:
            w.fail(f"exchange {k}: READY went high while LINE was not at rest")
        k += 1


def peers(w, txns):
    return [station(w, txns), ready_watch(w)]


# ---- after the run ----
def check(w, txns, replies):
    for k in range(len(txns)):
        if k not in w.log:
            w.fail(f"exchange {k}: it did not take place, because READY did not go high for it")

    windows = [w.log[k]["window"] for k in range(len(txns)) if w.log[k]["window"]]
    for t, d in w.drives["LINE"]:
        if d is not None and not any(a <= t <= b for a, b in windows):
            k = max((n for n in range(len(txns)) if w.log[n]["start"] <= t), default=0)
            w.fail(f"exchange {k}: the device drove LINE outside its reply")

    if w.trace["READY"][0][1] != 0:
        w.fail("exchange 0: READY was high before transact was called")
    edges = w.edges("READY")
    for k in range(len(txns)):
        start = w.log[k]["start"]
        mine = edges[2 * k:2 * k + 2]
        if len(mine) < 2:
            w.fail(f"exchange {k}: READY did not go low within 400 ticks after the first edge")
        if mine[1][0] < start:
            w.fail(f"exchange {k}: READY went low before the first edge of the message")
        if mine[1][0] > start + 400 + GRACE:
            w.fail(f"exchange {k}: READY did not go low within 400 ticks after the first edge")
    if len(edges) > 2 * len(txns):
        w.fail(f"exchange {len(txns) - 1}: READY changed again after the last exchange")

    if len(replies) != len(txns):
        w.fail(f"exchange {len(replies)}: transact returned nothing for it")
    for k, got in enumerate(replies):
        want = w.log[k]["result"]
        if not isinstance(got, dict):
            w.fail(f"exchange {k}: transact returned {got!r}, which is not a dict")
        if set(got) != set(want):
            w.fail(f"exchange {k}: transact returned a dict with the wrong keys")
        for key in ("status", "kind", "tag", "data", "answer"):
            if got[key] != want[key]:
                w.fail(f"exchange {k}: transact returned {key} = {got[key]!r} instead of {want[key]!r}")
