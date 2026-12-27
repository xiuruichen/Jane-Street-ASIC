"""Test of a DRIPLINE device (see sheet.md). The peer is the greenhouse controller."""

WIRES = {"CALL": "in", "BEAT": "out", "LANE": "bidir0", "RDY": "out"}
IDLE = {"CALL": 0}
READY = "RDY"
MAX_TICKS = 1_200_000
TAIL = 3000

GRACE = 2
READY_MAX = 50_000                                      # T0
KINDS = {"SENSE": (0x3, 1), "DOSE": (0x6, 3), "MARK": (0xC, 4)}      # code, nibbles of the body
CASES = ["sense", "dose", "over_both", "over_stock", "mark", "bad_channel",
         "to_all", "foreign", "bad_check", "bad_hinge", "surplus", "misfit"]
ANSWERED = CASES[:6]
MISFITS = ["cut", "cut", "unknown", "nibble", "long"]   # "misfit" becomes one of these


# ---- coding ----
def nibbles(value, count):
    return [(value >> (4 * i)) & 15 for i in reversed(range(count))]


def number(nibs):
    out = 0
    for n in nibs:
        out = out * 16 + n
    return out


def check_value(nibs, start):
    w = start
    for n in nibs:
        w = (w + n) & 255
        w = (((w << 3) | (w >> 5)) & 255) ^ 0x2D
    return w


def to_cells(nibs):
    out = []
    for n in nibs:
        out += [(n >> 3) & 1, (n >> 2) & 1, (n >> 1) & 1, n & 1, 1 - (n & 1)]
    return out


# ---- what the user is told ----
def transactions(rng):
    low_stock = [True, False] * (len(CASES) // 2)
    rng.shuffle(low_stock)
    out = []
    for low in low_stock:
        a = rng.randint(1, 2000)
        b = rng.randint(a + 1, 4000)
        out.append({"unit": rng.randint(0, 14), "stock": a if low else b,
                    "heat": rng.randint(0, 4095), "limit": b if low else a})
    return out


# ---- the requests of the peer and what must follow from them ----
def plan(rng, txns):
    """(case, unit) for each exchange. Every case occurs in every run, and the last request must be answered."""
    cases = list(CASES)
    while True:
        rng.shuffle(cases)
        if cases[-1] not in ANSWERED:
            continue
        s, m = txns[cases.index("over_stock")], txns[cases.index("to_all")]
        if s["stock"] < s["limit"] and m["limit"] < m["stock"]:
            break
    abroad = rng.choice(["bad_check", "bad_hinge"])     # one of the two always carries another unit's number
    out = []
    for case, txn in zip(cases, txns):
        own = txn["unit"]
        other = (own + rng.randint(1, 14)) % 15
        unit = own
        if case == "to_all":
            unit = 15
        elif case in ("foreign", abroad):
            unit = other
        elif case in ("surplus", "misfit"):
            unit = rng.choice([own, own, other, 15])
        out.append((rng.choice(MISFITS) if case == "misfit" else case, unit))
    return out


def any_request(rng, txn):
    kind = rng.choice(["SENSE", "DOSE", "MARK"])
    if kind == "SENSE":
        return kind, [rng.randint(0, 2)]
    if kind == "DOSE":
        return kind, nibbles(rng.randint(0, min(txn["stock"], txn["limit"])), 3)
    return kind, nibbles(rng.randint(0, 65535), 4)


def decide(txn, kind, body):
    """(status, body of the reply, value for the user)"""
    v = number(body)
    if kind == "SENSE":
        if v > 2:
            return 5, [1], 1
        reading = txn[("stock", "heat", "limit")[v]]
        return 0xA, nibbles(reading, 3), reading
    if kind == "DOSE":
        if v > txn["limit"]:
            return 5, [2], 2
        if v > txn["stock"]:
            return 5, [3], 3
        return 0xA, nibbles(txn["stock"] - v, 3), v
    return 0xA, [], v


def result(result_, to=None, kind=None, tag=None, value=None):
    return {"result": result_, "to": to, "kind": kind, "tag": tag, "value": value}


def make(rng, case, unit, txn):
    """Returns the cells of the request, the nibbles of the reply (None: silence) and the return value."""
    tag = rng.randint(0, 15)
    small, large = sorted((txn["stock"], txn["limit"]))
    kind, body = any_request(rng, txn)
    if case == "sense":
        kind, body = "SENSE", [rng.randint(0, 2)]
    elif case == "bad_channel":
        kind, body = "SENSE", [rng.randint(3, 15)]
    elif case == "dose":
        kind, body = "DOSE", nibbles(rng.choice([small, rng.randint(0, small)]), 3)
    elif case == "over_stock":
        kind, body = "DOSE", nibbles(rng.randint(small + 1, large), 3)
    elif case == "over_both":
        kind, body = "DOSE", nibbles(rng.randint(large + 1, 4095), 3)
    elif case == "mark":
        kind, body = "MARK", nibbles(rng.randint(0, 65535), 4)
    elif case == "to_all" and rng.randint(0, 3) == 0:   # refused: above the limit, not above the stock
        kind, body = "DOSE", nibbles(rng.randint(small + 1, large), 3)
    code = KINDS[kind][0]
    if case == "unknown":
        code = rng.choice([c for c in range(16) if c not in (0x3, 0x6, 0xC)])
    if case == "nibble":
        body = body + [rng.randint(0, 15)]
    nibs = [unit, code, tag] + body
    chk = check_value(nibs, 0xB4)
    sent = chk ^ rng.randint(1, 255) if case == "bad_check" else chk
    cells = to_cells(nibs + nibbles(sent, 2))
    if case == "bad_hinge":
        cells[5 * rng.randrange(len(cells) // 5) + 4] ^= 1
    if case == "cut":
        cells = cells[:rng.randint(1, len(cells) - 1)]
    if case == "surplus":                               # a good request and 1 to 4 cells more
        cells += [rng.randint(0, 1) for _ in range(rng.randint(1, 4))]
    if case == "long":                                  # a good request and cells up to a total of 46 to 60
        cells += [rng.randint(0, 1) for _ in range(rng.randint(46, 60) - len(cells))]
    if case in ("bad_check", "bad_hinge", "surplus", "cut", "unknown", "nibble", "long"):
        return cells, None, result("damaged")
    if case == "foreign":
        return cells, None, result("foreign")
    status, answer, value = decide(txn, kind, body)
    back = result("done" if status == 0xA else "refused", "all" if unit == 15 else "me", kind, tag, value)
    if unit == 15:
        return cells, None, back
    reply = [status, tag] + answer
    return cells, reply + nibbles(check_value(reply, chk), 2), back


WHY = {"to_all": "a request to all units", "foreign": "a request to another unit",
       "bad_check": "a request with a wrong check field", "bad_hinge": "a request with a wrong hinge",
       "surplus": "a request with 1 to 4 surplus cells", "cut": "a request with too few cells",
       "unknown": "a request with an unknown kind", "nibble": "a request with a surplus nibble",
       "long": "a request with far too many cells"}


# ---- the peer ----
def controller(w, txns):
    cases = plan(w.rng, txns)
    for k, txn in enumerate(txns):
        case, unit = cases[k]
        cells, reply, back = make(w.rng, case, unit, txn)
        yield from w.begun(k)
        yield from w.sleep(w.span(50, 300, 2000) - 1)
        if not w.level("RDY"):
            w.fail(f"exchange {k}: RDY went low before CALL rose")
        name = f"exchange {k}"
        w.drive("CALL", 1)
        call = w.t + 1
        t = yield from w.edge("BEAT", "rise", 400 + GRACE + 2)
        if t is None or t - call > 400 + GRACE:
            w.fail(f"{name}: BEAT did not start within 400 ticks after CALL rose (T3)")
        if t - call < 40 - GRACE:
            w.fail(f"{name}: BEAT started {t - call} ticks after CALL rose, at least 40 are required (T3)")
        rises = 0
        for i, bit in enumerate(cells):
            where = f"{name}, request cell {i + 1}"
            if i:
                t = yield from next_rise(w, f, where, "the device stopped before the cell with CALL low, or ")
            rises += 1
            yield from w.sleep(w.span(6, 14, 22) - 1)
            w.drive("LANE", bit)
            if i == len(cells) - 1:
                w.drive("CALL", 0)
            f = yield from next_fall(w, t, where)
        yield from w.sleep(w.span(10, 20, 40) - 1)
        w.release("LANE")
        end, falls = f, []
        if w.level("BEAT"):
            w.fail(f"{name}: BEAT rose less than 80 ticks after the last request cell (T8)")
        if reply is None:
            t = yield from w.edge("BEAT", "rise", end + 600 - w.t)
            if t is not None:
                w.fail(f"{name}: {WHY[case]} must not be answered, but BEAT rose "
                       f"{t - end} ticks after the last request cell")
        else:
            t = yield from w.edge("BEAT", "rise", end + 140 + GRACE + 1 - w.t)
            if t is None or t - end > 140 + GRACE:
                w.fail(f"{name}: no reply within 140 ticks after the last request cell (T8)")
            if t - end < 80 - GRACE:
                w.fail(f"{name}: BEAT rose {t - end} ticks after the last request cell, at least 80 are required (T8)")
            want, got = to_cells(reply), []
            for i in range(len(want)):
                where = f"{name}, reply cell {i + 1} of {len(want)}"
                if i:
                    t = yield from next_rise(w, f, where, "the reply is too short, or ")
                rises += 1
                f = yield from next_fall(w, t, where)
                falls.append(f)
                got.append(w.level("LANE"))
            compare(w, name, got, reply)
            if (yield from w.edge("BEAT", "rise", 200)) is not None:
                w.fail(f"{name}: BEAT went on after the {len(want)} cells of the reply")
        w.log["ex"].append({"call": call, "end": end, "falls": falls, "rises": rises, "back": back,
                            "what": WHY.get(case, "a good request")})


def next_rise(w, f, where, hint):
    t = yield from w.edge("BEAT", "rise", f + 48 + GRACE + 1 - w.t)
    if t is None or t - f > 48 + GRACE:
        w.fail(f"{where}: {hint}BEAT stayed low longer than 48 ticks before it (T5)")
    if t - f < 36 - GRACE:
        w.fail(f"{where}: BEAT was low for only {t - f} ticks before it, at least 36 are required (T5)")
    return t


def next_fall(w, t, where):
    f = w.t
    if w.level("BEAT"):
        f = yield from w.edge("BEAT", "fall", t + 48 + GRACE + 1 - w.t)
    if f is None or f - t > 48 + GRACE:
        w.fail(f"{where}: BEAT stayed high longer than 48 ticks (T4)")
    if f - t < 36 - GRACE:
        w.fail(f"{where}: BEAT was high for less than 36 ticks (T4)")
    return f


def compare(w, name, got, reply):
    """The cells of a reply against the nibbles that it must have."""
    nibs = []
    for i in range(0, len(got), 5):
        nibs.append(got[i] * 8 + got[i + 1] * 4 + got[i + 2] * 2 + got[i + 3])
    if nibs[0] != reply[0]:
        w.fail(f"{name}: the status of the reply is {nibs[0]:X}, it must be {reply[0]:X}")
    if nibs[1] != reply[1]:
        w.fail(f"{name}: the tag of the reply is {nibs[1]:X}, it must be {reply[1]:X}")
    if nibs[2:-2] != reply[2:-2]:
        w.fail(f"{name}: the body of the reply is {show(nibs[2:-2])}, it must be {show(reply[2:-2])}")
    if nibs[-2:] != reply[-2:]:
        w.fail(f"{name}: the check field of the reply is {show(nibs[-2:])}, it must be {show(reply[-2:])}")
    for i in range(0, len(got), 5):
        if got[i + 4] == got[i + 3]:
            w.fail(f"{name}: the hinge of nibble {i // 5 + 1} of the reply is wrong")


def show(nibs):
    return " ".join(f"{n:X}" for n in nibs)


def handovers(w, txns):
    """Notes when the user asked for each exchange."""
    for k in range(len(txns)):
        while w.txn < k:
            yield ("c", ("*",), None)
        w.log["begin"].append(w.t)


def peers(w, txns):
    w.log["ex"], w.log["begin"] = [], []
    return [handovers(w, txns), controller(w, txns)]


# ---- after the run ----
def check(w, txns, replies):
    done = w.log["ex"]
    if len(done) < len(txns):
        w.fail(f"exchange {len(done)}: it did not take place, or was not finished on the wires")
    check_ready(w, done)
    if len(w.edges("BEAT")) != 2 * sum(e["rises"] for e in done) or w.trace["BEAT"][0][1]:
        w.fail("BEAT was not low all the time outside the cells of the exchanges")
    check_lane(w, done)
    for k, e in enumerate(done):
        got = replies[k] if k < len(replies) else None
        if got != e["back"]:
            w.fail(f"exchange {k}: transact returned {got!r} after {e['what']}, it must be {e['back']!r}")


def check_ready(w, done):
    if w.trace["RDY"][0][1]:
        w.fail("RDY was high before transact was called for exchange 0")
    edges = w.edges("RDY")
    for k, e in enumerate(done):
        pair = edges[2 * k:2 * k + 2]
        if pair and pair[0][0] < w.log["begin"][k] - GRACE:
            w.fail(f"exchange {k}: RDY went high before transact was called for it")
        if pair and pair[0][0] > w.log["begin"][k] + READY_MAX + GRACE:
            w.fail(f"exchange {k}: RDY went high later than {READY_MAX} ticks after transact was called (T0)")
        if not pair or pair[0][0] > e["call"]:
            w.fail(f"exchange {k}: RDY went low and high again before CALL rose")
        if len(pair) < 2 or pair[1][0] > e["call"] + 400 + GRACE:
            w.fail(f"exchange {k}: RDY did not go low within 400 ticks after CALL rose (T2)")
        if pair[1][0] < e["call"]:
            w.fail(f"exchange {k}: RDY went low before CALL rose")
    if len(edges) > 2 * len(done):
        w.fail("RDY went high again after the last exchange")


def check_lane(w, done):
    spans, start = [], None                             # times in which the device drives LANE
    for t, d in w.drives["LANE"]:
        if d is not None and start is None:
            start = t
        elif d is None and start is not None:
            spans.append((start, t))
            start = None
    if start is not None:
        spans.append((start, 1 << 60))
    for k, e in enumerate(done):
        after = done[k + 1]["call"] if k + 1 < len(done) else 1 << 60
        mine = [s for s in spans if s[0] < after]
        spans = spans[len(mine):]
        falls = e["falls"]
        if not falls:
            if mine:
                w.fail(f"exchange {k}: the device drove LANE although it must stay silent")
            continue
        if not mine:
            w.fail(f"exchange {k}: the device did not drive LANE during its reply")
        first, last = mine[0]
        if first < e["end"] + 60 - GRACE:
            w.fail(f"exchange {k}: the device drove LANE earlier than 60 ticks after the last request cell (T9)")
        if first > falls[0] - 16 + GRACE:
            w.fail(f"exchange {k}: the device drove LANE too late for the first reply cell (T10)")
        if last < falls[-1] + 10 - GRACE:
            w.fail(f"exchange {k}: the device let go of LANE before the reply was over (T12)")
        if last > falls[-1] + 60 + GRACE:
            w.fail(f"exchange {k}: the device let go of LANE later than 60 ticks after the last reply cell (T12)")
        if len(mine) > 1:
            w.fail(f"exchange {k}: the device drove LANE again after its reply")
        for i, f in enumerate(falls):
            if w.edges("LANE", f - 16 + GRACE + 1, f + 1):
                w.fail(f"exchange {k}, reply cell {i + 1}: LANE changed less than 16 ticks before BEAT fell (T10)")
            if w.edges("LANE", f + 1, f + 10 - GRACE):
                w.fail(f"exchange {k}, reply cell {i + 1}: LANE changed less than 10 ticks after BEAT fell (T11)")
