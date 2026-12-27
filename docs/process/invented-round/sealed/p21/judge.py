"""Test for Stillwire: plays the dosing controller and judges the cartridge."""

W = ("W0", "W1", "W2", "W3")
WIRES = {"W0": "bidir0", "W1": "bidir0", "W2": "bidir0", "W3": "bidir0", "RDY": "out"}
IDLE = {}
READY = "RDY"
MAX_TICKS = 1_100_000
TAIL = 3000

GRACE = 2
N = 12
MARK = 15
START = 0x6C3
POLY = 0xE59
KIND = {"ASK": 1, "DRAW": 2, "TUNE": 3, "TICK": 4, "NOTE": 5}
FULL, CAPPED, DRAINED = 10, 11, 12


# ---- coding ----
def crc(data, reg):
    for byte in data:
        reg ^= byte
        for _ in range(8):
            reg = (reg >> 1) ^ POLY if reg & 1 else reg >> 1
    return reg


def dibits_of(value, count):
    return [(value >> (2 * i)) & 3 for i in range(count)]


def number(dibits):
    return sum(d << (2 * i) for i, d in enumerate(dibits))


def masks_of(data, check):
    dibits = [d for byte in data for d in dibits_of(byte, 4)] + dibits_of(check, 6)
    return [MARK] + [MARK ^ (1 << d) for d in dibits] + [MARK]


def low_high(value):
    return [value & 255, value >> 8]


def states_text(data, check):
    state, out = 0, ""
    for m in masks_of(data, check):
        state ^= m
        out += "%X" % state
    return out


# the worked example of the sheet
assert crc([0x23, 0x2C, 0x01], START) == 0xCAB
assert crc([0xA3, 0x2C, 0x01, 0xBC, 0x02], 0xCAB) == 0x6E9
assert states_text([0x23, 0x2C, 0x01], 0xCAB) == "F86D3DA1F2C2CB0B0E96"
assert states_text([0xA3, 0x2C, 0x01, 0xBC, 0x02], 0x6E9) == "F86D68F4A7979707C79794F4385A"


# ---- what the user is told ----
def transactions(rng):
    slot = rng.randint(0, 14)
    special = rng.sample(range(N - 1), 4)       # one brimful cartridge and three nearly empty ones
    return [{"slot": slot,
             "stock": rng.randint(60000, 65535) if k == special[0] else
                      rng.randint(20, 190) if k in special else rng.randint(2000, 59999),
             "warmth": rng.randint(0, 255)} for k in range(N)]


# ---- the controller ----
def make_plan(rng, txns):
    """Every run holds every case; the last exchange reads back all registers."""
    n = len(txns)
    plan = [None] * n
    plan[n - 1] = "ASK_ALL"
    plan[rng.choice([k for k in range(n - 1) if txns[k]["stock"] < 200])] = "DRAINED"
    plan[rng.choice([k for k in range(n - 1) if txns[k]["stock"] >= 60000])] = "CAPPED"     # above every limit used
    rest = ["ASK", "FULL", "EXACT", "TUNE", "TICK", "TICK", "NOTE", "OTHER_TUNE", "OTHER_ANY"]
    rng.shuffle(rest)
    for k in range(n):
        if plan[k] is None:
            plan[k] = rest.pop()
    return plan


def compose(rng, case, txn, reg):
    """Returns command bytes, reply bytes (None: no reply), and kind and data of the return value. Updates reg."""
    slot, stock, limit = txn["slot"], txn["stock"], reg["limit"]
    ok = FULL * 16 + slot
    if case in ("ASK", "ASK_ALL"):
        pick = 15 if case == "ASK_ALL" else rng.randint(1, 15)
        reply = [ok]
        if pick & 1:
            reply += low_high(stock)
        if pick & 2:
            reply += [txn["warmth"]]
        if pick & 4:
            reply += low_high(limit)
        if pick & 8:
            reply += low_high(reg["age"])
        return [KIND["ASK"] * 16 + slot, pick], reply, "ASK", pick
    if case in ("FULL", "EXACT", "CAPPED", "DRAINED"):
        most = min(limit, stock)
        if case == "FULL":
            amount = rng.randint(1, most - 1)
        elif case == "EXACT":
            amount = most
        else:
            amount = rng.randint(most + 1, 65535)
        granted = min(amount, most)
        outcome = FULL if amount <= most else CAPPED if limit <= stock else DRAINED
        return ([KIND["DRAW"] * 16 + slot] + low_high(amount),
                [outcome * 16 + slot] + low_high(granted) + low_high(stock - granted),
                "DRAW", [amount, granted])
    if case == "TUNE":
        new = rng.randint(32768, 59999)         # needs all 16 bits, yet the CAPPED stock is larger
        reg["limit"] = new
        return [KIND["TUNE"] * 16 + slot] + low_high(new), [ok] + low_high(limit), "TUNE", new
    if case == "TICK":
        minutes = rng.randint(32768, 65535)     # the first needs all 16 bits, the second passes 65536
        reg["age"] = (reg["age"] + minutes) & 0xFFFF
        return [KIND["TICK"] * 16 + 15] + low_high(minutes), None, "TICK", reg["age"]
    if case == "NOTE":
        text = [rng.randint(0, 255) for _ in range(rng.randint(2, 12))]
        return [KIND["NOTE"] * 16 + slot] + text, [ok, len(text)], "NOTE", text
    other = rng.choice([s for s in range(15) if s != slot])
    what = "TUNE" if case == "OTHER_TUNE" else rng.choice(["ASK", "DRAW", "NOTE"])
    if what == "TUNE":
        body = low_high(rng.randint(2000, 32767))       # never a value that limit has in this run
    elif what == "ASK":
        body = [rng.randint(1, 15)]
    elif what == "DRAW":
        body = low_high(rng.randint(0, 65535))
    else:
        body = [rng.randint(0, 255) for _ in range(rng.randint(1, 12))]
    return [KIND[what] * 16 + other] + body, None, "OTHER", None


def state_of(w):
    return sum(w.level(n) << i for i, n in enumerate(W))


def send(w, masks, tick):
    """Sends a frame whose first edge is at ``tick`` (at least w.t + 2) and hands the wires over.
    Returns the first edge of the closing mark."""
    state, last = 0, tick
    for m in masks:
        flips = [i for i in range(4) if m >> i & 1]
        skew = w.span(0, 2, 6)
        late = {i: w.rng.randint(0, skew) for i in flips}
        late[w.rng.choice(flips)] = 0
        state ^= m
        for i in sorted(flips, key=lambda i: late[i]):
            yield from w.until(tick + late[i] - 1)
            w.drive(W[i], state >> i & 1)
        last = tick
        tick += w.span(100, 120, 140)
    yield from w.until(last + w.span(100, 120, 140) - 1)
    for n in W:
        w.drive(n, 0)
    yield from w.until(last + w.span(160, 200, 240) - 1)
    for n in W:
        w.release(n)
    return last


def receive(w, k, close):
    """Reads the reply. Returns the first edge of its closing mark and its dibits."""
    if (yield from w.change(W, close + 480 + GRACE - w.t)) is None:
        w.fail("exchange %d: no reply began before the deadline of 480 ticks after the closing mark" % k)
    t0 = w.t
    if t0 < close + 300 - GRACE:
        w.fail("exchange %d: the reply began %d ticks after the closing mark, allowed are 300 to 480" % (k, t0 - close))
    old, count, dibits = 0, 0, []
    while True:
        yield from w.until(t0 + 12 + GRACE)
        if w.done >= k:
            w.fail("exchange %d: transact returned before the reply was over" % k)
        new = state_of(w)
        m = old ^ new
        if any(len(w.edges(n, t0, w.t + 1)) > 1 for n in W):
            w.fail("exchange %d: a wire has more than one edge in symbol %d of the reply" % (k, count))
        if count == 0 and m != MARK:
            w.fail("exchange %d: the reply does not start with an opening mark (all four wires within 12 ticks)" % k)
        if count > 0 and m == MARK:
            break
        if m != MARK:
            still = [i for i in range(4) if not m >> i & 1]
            if len(still) != 1:
                w.fail("exchange %d: symbol %d of the reply does not flip three or four wires within 12 ticks "
                       "(state %X to %X)" % (k, count, old, new))
            dibits.append(still[0])
        if count > 100:
            w.fail("exchange %d: the reply has no closing mark after 100 symbols" % k)
        if (yield from w.change(W, t0 + 144 + GRACE - w.t)) is None:
            w.fail("exchange %d: symbol %d of the reply lasts longer than 144 ticks" % (k, count))
        if w.t - t0 < 96 - GRACE:
            w.fail("exchange %d: symbol %d of the reply lasts %d ticks, allowed are 96 to 144" % (k, count, w.t - t0))
        old, t0, count = new, w.t, count + 1
    # the fold and the release; transact may return only when no wire is driven any more
    while w.t < t0 + 260 + GRACE + 2:
        if w.done >= k and any(w.dev[n] is not None for n in W):
            w.fail("exchange %d: transact returned before the wires were released" % k)
        yield from w.sleep(1)
    for i, n in enumerate(W):
        got = w.edges(n, t0 + 12 + GRACE + 1, w.t + 1)
        if not new >> i & 1:
            if got:
                w.fail("exchange %d: %s changes after the closing mark of the reply although it is already low" % (k, n))
        elif len(got) != 1 or not t0 + 96 - GRACE <= got[0][0] <= t0 + 144 + GRACE:
            w.fail("exchange %d: %s must fall once, 96 to 144 ticks after the closing mark of the reply (fold)" % (k, n))
    return t0, dibits


def controller(w, txns):
    reg = {"limit": 500, "age": 0}
    plan = make_plan(w.rng, txns)
    for k, txn in enumerate(txns):
        yield from w.begun(k)
        rises = [t for t, v in w.edges("RDY") if v]
        if not rises:
            w.fail("RDY is not low after setup")
        if rises[-1] < w.log["called"][k] - GRACE:
            w.fail("exchange %d: RDY went high before transact was called for it" % k)
        first = rises[-1] + w.span(200, 600, 1500)      # counted from the edge itself, not from when we look
        yield from w.until(first - 2)
        if w.level("RDY") != 1:
            w.fail("exchange %d: RDY went low before the opening mark" % k)
        command, reply, kind, data = compose(w.rng, plan[k], txn, reg)
        check_field = crc(command, START)
        close = yield from send(w, masks_of(command, check_field), first)
        falls = w.edges("RDY", first)
        if not falls or falls[0][0] > first + 400 + GRACE:
            w.fail("exchange %d: RDY did not go low within 400 ticks after the first edge of the opening mark" % k)
        end = None
        if reply is None:
            moved = yield from w.change(W, close + 260 - GRACE - 1 - w.t)
            if moved is None:
                if w.done >= k:
                    w.fail("exchange %d: transact returned before 260 ticks after the closing mark" % k)
                # RDY rising for the next exchange ends the watch; check() still sees every later drive
                moved = yield from w.change(W + ("RDY",), close + 700 - w.t)
            if moved in W:
                w.fail("exchange %d: the device replied to a message that must not be answered (%s)"
                       % (k, "TICK" if kind == "TICK" else "for another slot"))
        else:
            end, dibits = yield from receive(w, k, close)
            if len(dibits) != 4 * len(reply) + 6:
                w.fail("exchange %d: the reply to %s has %d dibits between the marks, expected %d"
                       % (k, kind, len(dibits), 4 * len(reply) + 6))
            got = [number(dibits[i:i + 4]) for i in range(0, len(dibits) - 6, 4)]
            field = number(dibits[-6:])
            if field != crc(got, check_field):
                w.fail("exchange %d: the check field of the reply is 0x%03X, but its bytes %s need 0x%03X"
                       % (k, field, " ".join("%02X" % b for b in got), crc(got, check_field)))
            if got != reply:
                w.fail("exchange %d: wrong data in the reply to %s: got %s, expected %s"
                       % (k, kind, " ".join("%02X" % b for b in got), " ".join("%02X" % b for b in reply)))
        w.log["done"].append({"first": first, "close": close, "end": end,
                              "expect": {"kind": kind, "data": data, "check": check_field}})


def clerk(w, n):
    """Notes when transact was called for each exchange."""
    for k in range(n):
        while w.txn < k:
            yield ("c", ("*",), None)
        w.log["called"].append(w.t)


def peers(w, txns):
    w.log["done"], w.log["called"] = [], []
    return [clerk(w, len(txns)), controller(w, txns)]


# ---- after the run ----
def check(w, txns, replies):
    done, called = w.log["done"], w.log["called"]
    if len(done) < len(txns):
        w.fail("exchange %d never took place completely: RDY did not ask for it" % len(done))

    # who drove the shared wires, and when
    for n in W:
        held, since = [], None
        for t, v in w.drives[n]:
            if v is not None and since is None:
                since = t
            elif v is None and since is not None:
                held.append((since, t))
                since = None
        if since is not None:
            held.append((since, None))
        used = set()
        for a, b in held:
            k = next((k for k, x in enumerate(done) if x["end"] is not None and x["close"] <= a <= x["end"]), None)
            if k is None:
                w.fail("the device drives %s at tick %d, where it has no reply to send" % (n, a))
            if k in used:
                w.fail("exchange %d: the device takes %s more than once" % (k, n))
            used.add(k)
            if a < done[k]["close"] + 260 - GRACE:
                w.fail("exchange %d: the device drives %s earlier than 260 ticks after the closing mark" % (k, n))
            if b is None or b > done[k]["end"] + 260 + GRACE:
                w.fail("exchange %d: the device did not release %s within 260 ticks after its closing mark" % (k, n))
            if b < done[k]["end"] + 160 - GRACE:
                w.fail("exchange %d: the release of %s came earlier than 160 ticks after the closing mark" % (k, n))

    # RDY: low at first, then one high period per exchange
    if w.trace["RDY"][0][1] != 0:
        w.fail("RDY is not low after setup")
    edges = w.edges("RDY")
    rises, falls = [t for t, v in edges if v], [t for t, v in edges if not v]
    for k, x in enumerate(done):
        if k >= len(rises) or k >= len(falls):
            w.fail("exchange %d: RDY has no high period of its own" % k)
        if rises[k] < called[k] - GRACE:
            w.fail("exchange %d: RDY went high before transact was called for it" % k)
        if not x["first"] <= falls[k] <= x["first"] + 400 + GRACE:
            w.fail("exchange %d: RDY must go low 0 to 400 ticks after the first edge of the opening mark" % k)
    if len(rises) != len(done) or len(falls) != len(done):
        w.fail("RDY has %d high periods for %d exchanges" % (len(rises), len(done)))

    # what the user got
    if len(replies) != len(done):
        w.fail("transact returned %d times for %d exchanges" % (len(replies), len(done)))
    for k, x in enumerate(done):
        if replies[k] != x["expect"]:
            w.fail("exchange %d: transact returned %r, expected %r" % (k, replies[k], x["expect"]))
