"""Test of a Hingewire device (sheet.md). Plays the pump head."""

WIRES = {"ORD": "out", "ANS": "in"}
IDLE = {"ANS": 0}
READY = None
MAX_TICKS = 1_200_000           # 8 first orders at PATIENCE and all other times at their maximum take about 1,040,000
TAIL = 3000

GRACE = 2
PATIENCE = 100_000
SLOT, CELL, LEAD, TOL = 32, 160, 64, 8
SALT = {"order": 1000, "answer": 2000, "seal": 3000}
SIZE = {"order": 5, "seal": 2}
OFFER, WAIT, NEVER = 5, 9, 14
TAKE, DROP = 12, 6

# What the peer does after each order. "exact", "short", "rich" and "over" are offers with different stocks.
# Two more exchanges, a probe and one with a sum of 17 bits, are added in transactions() and peers().
SCRIPTS = [
    ["exact"],
    ["stale never", "short"],
    ["damaged never", "never"],
    ["wait", "damaged", "silent", "rich"],
    ["damaged", "wait", "stale", "wait"],
    ["silent", "damaged", "stale", "silent"],
]


def transactions(rng):
    txns = []
    for i in range(len(SCRIPTS)):
        volume = rng.randint(1, 40000)
        txns.append({"action": i + 1 if i < 2 else rng.randint(1, 2), "volume": volume,
                     "reserve": rng.randint(0, 60000 - volume)})
    volume = rng.randint(0, 40000)
    txns.append({"action": 3, "volume": volume, "reserve": rng.randint(0, 60000 - volume)})
    volume = rng.randint(30000, 65535)          # volume + reserve needs 17 bits
    txns.append({"action": rng.randint(1, 2), "volume": volume, "reserve": rng.randint(65536 - volume, 65535)})
    rng.shuffle(txns)
    first = rng.randint(0, 15)
    return [{"action": t["action"], "channel": rng.randint(0, 15), "seq": (first + k) % 16, "volume": t["volume"],
             "rate": rng.randint(0, 255), "reserve": t["reserve"]} for k, t in enumerate(txns)]


def with_check(data, salt):
    c = (salt + sum((7 + 12 * i) * b for i, b in enumerate(data))) % 4093
    field = 4096 * len(data) + c
    return list(data) + [field >> 8, field & 255]


def to_pairs(data):
    return [(b >> s) & 3 for b in data for s in (6, 4, 2, 0)]


def read_frame(w, k, kind, label, since=None, lo=0, hi=0, what=""):
    """Reads one frame of the device; returns its data bytes, check field included, and the tick of its last edge."""
    timeout = PATIENCE + GRACE + 1 if since is None else since + hi + GRACE + 1 - w.t
    got = yield from w.wait("ORD", 1, timeout)
    if got is None:
        if since is None:
            w.fail(f"exchange {k}: the {label} was not started within {PATIENCE} ticks")
        w.fail(f"exchange {k}: the {label} was not started within {hi} ticks after the last edge of the {what}")
    rise = w.edges("ORD")[-1][0]
    if since is None:
        if w.edges("ORD", w.log["end"] + 1, rise):
            w.fail(f"exchange {k - 1}: ORD moved after the exchange was over" if k else
                   "ORD moved before the first exchange")
        if w.txn > k:
            w.fail(f"exchange {k}: it was not carried out on the wires, no order was sent")
    else:
        if rise - since > hi + GRACE:
            w.fail(f"exchange {k}: the {label} was not started within {hi} ticks after the last edge of the {what}")
        if rise - since < lo - GRACE:
            w.fail(f"exchange {k}: the {label} started too early, {rise - since} ticks after the last edge of the "
                   f"{what} instead of at least {lo}")

    fall = yield from w.wait("ORD", 0, rise + 320 + TOL + GRACE + 1 - w.t)
    if fall is None or not 320 - TOL - GRACE <= fall - rise <= 320 + TOL + GRACE:
        w.fail(f"exchange {k}: the herald of the {label} is "
               + ("too long" if fall is None else f"{fall - rise} ticks long") + ", it must be 312 to 328")
    cells = 4 * (SIZE[kind] + 2)
    end = fall + LEAD + CELL * (cells - 1) + 4 * SLOT + TOL + GRACE
    yield from w.until(end + 1)
    w.log["end"] = end
    edges = [t for t, _ in w.edges("ORD", fall + 1, end + 1)]
    if len(edges) != cells:
        w.fail(f"exchange {k}: the {label} has {len(edges)} toggles after its herald, expected {cells}")
    pairs = []
    for i, t in enumerate(edges):
        at = t - fall - LEAD - CELL * i
        p = min(3, max(0, round(at / SLOT) - 1))
        if abs(at - SLOT * (p + 1)) > TOL + GRACE:
            w.fail(f"exchange {k}: the toggle of cell {i} of the {label} comes {at} ticks after the beginning of its "
                   "cell, allowed are 32, 64, 96 or 128, each with a tolerance of 8")
        pairs.append(p)
    data = [pairs[i] << 6 | pairs[i + 1] << 4 | pairs[i + 2] << 2 | pairs[i + 3] for i in range(0, cells, 4)]
    return data, edges[-1]


def compare(w, k, label, got, data, salt):
    for i, b in enumerate(data):
        if got[i] != b:
            w.fail(f"exchange {k}: byte {i} of the {label} is 0x{got[i]:02X}, expected 0x{b:02X}")
    want = with_check(data, salt)
    if got != want:
        w.fail(f"exchange {k}: the check field of the {label} is 0x{got[-2]:02X}{got[-1]:02X}, "
               f"expected 0x{want[-2]:02X}{want[-1]:02X}")


def send_answer(w, pairs, start):
    """Sends an answer whose herald rises at tick ``start``; returns the tick of its last edge."""
    yield from w.until(start - 1)
    w.drive("ANS", 1)
    fall = start + w.span(320 - TOL, 320, 320 + TOL)
    yield from w.until(fall - 1)
    w.drive("ANS", 0)
    level, at = 0, fall
    for i, p in enumerate(pairs):
        at = fall + LEAD + CELL * i + SLOT * (p + 1) + w.span(-TOL, 0, TOL)
        yield from w.until(at - 1)
        level ^= 1
        w.drive("ANS", level)
    yield from w.until(at)
    return at


def make_answer(w, txn, step):
    """Returns the data bytes of an answer and its pairs as they are sent."""
    rng, need = w.rng, txn["volume"] + txn["reserve"]
    seq, stock = txn["seq"], rng.randint(0, 65535)
    verdict = OFFER
    if step == "wait":
        verdict = WAIT
    elif step in ("never", "damaged never", "stale never"):
        verdict = NEVER
    elif step == "unknown":
        verdict = rng.choice([v for v in range(16) if v not in (OFFER, WAIT, NEVER)])
        stock = rng.randint(need + 1, 65535)
    elif step == "exact":
        stock = need
    elif step == "short":
        stock = need - 1
    elif step == "over":
        stock = rng.randint(need & 0xFFFF, 65535)
    else:
        stock = rng.randint(need + 1, 65535)
    if step.startswith("stale"):
        seq = (seq + rng.randint(1, 15)) % 16
    data = [verdict << 4 | seq, rng.randint(0, 255), stock >> 8, stock & 255]
    pairs = to_pairs(with_check(data, SALT["answer"]))
    if step.startswith("damaged"):
        i = rng.randint(4, len(pairs) - 1)
        pairs[i] = (pairs[i] + rng.randint(1, 3)) % 4
    return data, pairs


def pump(w, txns, scripts):
    if w.trace["ORD"][0][1] != 0:
        w.fail("ORD is not at its idle level 0 after the setup")
    for k, txn in enumerate(txns):
        yield from w.begun(k)
        since, lo, hi, what = None, 0, 0, ""
        expect = {"result": "lost", "tries": 4, "ticket": None, "stock": None, "reason": None}
        for n, step in enumerate(scripts[k], 1):
            label = f"order, try {n}"
            got, last = yield from read_frame(w, k, "order", label, since, lo, hi, what)
            data = [txn["action"] << 4 | txn["channel"], txn["seq"] << 4 | n,
                    txn["volume"] >> 8, txn["volume"] & 255, txn["rate"]]
            compare(w, k, label, got, data, SALT["order"])
            if step == "silent":
                since, lo, hi, what = last, 1500, 1900, "unanswered order"
                continue
            data, pairs = make_answer(w, txn, step)
            since = yield from send_answer(w, pairs, last + w.span(200, 400, 800))
            lo, hi, what = 120, 480, "answer"
            if w.edges("ORD", w.log["end"] + 1, w.t + 1):
                w.fail(f"exchange {k}: ORD moved before the answer to the {label} was over")
            stock = data[2] << 8 | data[3]
            if step == "never":
                expect = {"result": "refused", "tries": n, "ticket": None, "stock": stock, "reason": data[1]}
            elif step in ("exact", "short", "rich", "over"):
                take = txn["action"] != 3 and stock >= txn["volume"] + txn["reserve"]
                got, _ = yield from read_frame(w, k, "seal", "seal", since, lo, hi, what)
                compare(w, k, "seal", got, [(TAKE if take else DROP) << 4 | txn["seq"], data[1]], SALT["seal"])
                expect = {"result": "taken" if take else "dropped", "tries": n, "ticket": data[1], "stock": stock,
                          "reason": None}
        w.log["expect"].append(expect)


def peers(w, txns):
    w.log["end"] = 0            # last tick that belongs to a frame of the device
    w.log["expect"] = []        # what the user must get, one for each finished exchange
    plain = [list(s) for s in SCRIPTS]
    w.rng.shuffle(plain)
    scripts = []
    for txn in txns:
        if txn["action"] == 3:
            scripts.append(["unknown", "rich"])
        elif txn["volume"] + txn["reserve"] > 65535:
            scripts.append(["over"])
        else:
            scripts.append(plain.pop())
    return [pump(w, txns, scripts)]


def check(w, txns, replies):
    expect = w.log["expect"]
    if len(expect) < len(txns):
        w.fail(f"exchange {len(expect)}: it was not carried out on the wires to its end")
    if w.edges("ORD", w.log["end"] + 1):
        w.fail(f"exchange {len(txns) - 1}: ORD moved after the exchange was over")
    if len(replies) != len(txns):
        w.fail(f"transact returned {len(replies)} times, expected {len(txns)}")
    for k, (got, want) in enumerate(zip(replies, expect)):
        if not isinstance(got, dict):
            w.fail(f"exchange {k}: transact returned {got!r}, expected a dict")
        if set(got) != set(want):
            w.fail(f"exchange {k}: transact returned a dict with the keys {list(got)}, expected {list(want)}")
        for key, value in want.items():
            if got[key] != value:
                w.fail(f"exchange {k}: transact returned {key} = {got[key]!r}, expected {value!r}")
