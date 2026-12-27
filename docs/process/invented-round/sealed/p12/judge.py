"""Test for TAPSTER (see sheet.md). Plays the bar controller."""

WIRES = {"RDY": "out", "CK": "in", "LINE": "bidir0"}
IDLE = {"CK": 0}
READY = "RDY"
MAX_TICKS = 1_200_000
TAIL = 3000

GRACE = 2
REPLY_MIN, REPLY_MAX = 40, 480
VALID_MAX = 30
LETGO_MAX = 30
BUSY_MAX = 400
READY_MAX = 60_000          # twelve times this, plus all exchanges at their longest, stays below MAX_TICKS
REST = 700
WATCH = 500                 # the peer looks for the next RDY from here on: past REPLY_MAX, and before REST - longest lead

LOOK, POUR, TALLY, CHALK = 1, 2, 4, 7
SIZE = {LOOK: 3, POUR: 5, TALLY: 3, CHALK: 4}
CASES = ["look", "pour", "tally", "chalk", "short", "barred", "operand", "kind", "size", "count", "guard", "check"]


# ---- coding ----
def crc(data, start):
    r = start
    for byte in data:
        for j in range(8):
            f = (r ^ (byte >> j)) & 1
            r >>= 1
            if f:
                r ^= 0xC6
    return r


# the numbers printed on the sheet
assert crc([0x16], 0x5A) == 0xB7 and crc([0x16, 0x02], 0x5A) == 0xD3
assert crc([0xF0], 0xA6) == 0xB4 and crc([0xF0, 0x02], 0xA6) == 0xE6
assert [crc([0x96, 0x05, 0xDC, 0x2D][:n], 0xD3) for n in (1, 2, 3, 4)] == [0x3C, 0xC1, 0x7A, 0xA7]


def to_cells(data):
    out = []
    for i, byte in enumerate(data):
        bits = [(byte >> j) & 1 for j in range(8)]
        out += bits + [(sum(bits) + i) & 1]
    return out


def value(bits):
    return sum(b << j for j, b in enumerate(bits[:8]))


def decide(cells, txn):
    """What must follow from a request: (reply bytes or None, return value without the receipt)."""
    def garbled(reason):
        body = [0xF0, reason]
        return body + [crc(body, 0xA6)], {"event": "garbled", "ticket": None, "fields": [reason]}

    if len(cells) % 9:
        return garbled(1)
    groups = [cells[i:i + 9] for i in range(0, len(cells), 9)]
    if any((sum(g) + i) & 1 for i, g in enumerate(groups)):
        return garbled(2)
    data = [value(g) for g in groups]
    if crc(data[:-1], 0x5A) != data[-1]:
        return garbled(3)
    kind, ticket, args = data[0] >> 4, data[0] & 15, data[1:-1]

    def answer(code, body, event, fields):
        msg = [code << 4 | ticket] + body
        return msg + [crc(msg, data[-1])], {"event": event, "ticket": ticket, "fields": fields}

    def refused(reason):
        return answer(0xE, [reason], "refused", [kind, reason])

    if kind not in SIZE:
        return refused(1)
    if len(data) != SIZE[kind]:
        return refused(2)
    if kind == CHALK:
        return None, {"event": "chalk", "ticket": ticket, "fields": [args[0] << 8 | args[1]]}
    if kind == TALLY:
        mask = args[0]
        if not 1 <= mask <= 15:
            return refused(3)
        s = sum(v for n, v in enumerate(txn["stock"]) if mask >> n & 1)
        return answer(0xB, [s >> 16, s >> 8 & 255, s & 255], "tally", [mask])
    tap = args[0]
    if kind == LOOK:
        if tap > 3:
            return refused(3)
        s = txn["stock"][tap]
        return answer(0x9, [s >> 8, s & 255, txn["warmth"]], "look", [tap])
    amount = args[1] << 8 | args[2]
    if tap > 3 or amount == 0:
        return refused(3)
    if txn["barred"] >> tap & 1:
        return refused(4)
    if amount > txn["stock"][tap]:
        return refused(5)
    s = txn["stock"][tap] - amount
    return answer(0xA, [s >> 8, s & 255], "pour", [tap, amount])


# ---- what happens in the run ----
def transactions(rng):
    out = []
    for _ in CASES:
        stock = []
        for _ in range(4):
            v = rng.choice([rng.randint(1, 65000), rng.randint(256, 5000)])
            if v >> 8 == v & 255:
                v += 1
            stock.append(v)
        out.append({"stock": stock, "barred": rng.randint(1, 14), "warmth": rng.randint(0, 255)})
    return out


def make_request(rng, case, txn):
    """The cells of a request for this case."""
    stock = txn["stock"]
    is_open = [n for n in range(4) if not txn["barred"] >> n & 1]
    is_barred = [n for n in range(4) if txn["barred"] >> n & 1]

    def pair(v):
        return [v >> 8, v & 255]

    def frame(kind, args):
        body = [kind << 4 | rng.randint(0, 15)] + args
        return to_cells(body + [crc(body, 0x5A)])

    def some_bytes(n):
        return [rng.randint(0, 255) for _ in range(n)]

    def plain(kind):
        if kind == LOOK:
            return frame(LOOK, [rng.randint(0, 3)])
        if kind == TALLY:
            return frame(TALLY, [rng.randint(1, 15)])
        if kind == CHALK:
            return frame(CHALK, some_bytes(2))
        tap = rng.choice(is_open)
        amount = rng.choice([stock[tap], rng.randint(1, stock[tap]), rng.randint(1, stock[tap])])
        return frame(POUR, [tap] + pair(amount))

    if case in ("look", "pour", "tally", "chalk"):
        return plain({"look": LOOK, "pour": POUR, "tally": TALLY, "chalk": CHALK}[case])
    if case == "short":
        tap = rng.choice(is_open)
        return frame(POUR, [tap] + pair(rng.choice([stock[tap] + 1, rng.randint(stock[tap] + 1, 65535)])))
    if case == "barred":
        return frame(POUR, [rng.choice(is_barred)] + pair(rng.randint(1, 65535)))
    if case == "operand":
        return rng.choice([
            lambda: frame(LOOK, [rng.randint(4, 255)]),
            lambda: frame(POUR, [rng.randint(4, 255)] + pair(rng.randint(1, 65535))),
            lambda: frame(POUR, [rng.randint(0, 3), 0, 0]),
            lambda: frame(TALLY, [rng.choice([0, rng.randint(16, 255)])]),
        ])()
    if case == "kind":
        return frame(rng.choice([n for n in range(16) if n not in SIZE]), some_bytes(rng.randint(0, 6)))
    if case == "size":
        kind = rng.choice(sorted(SIZE))
        return frame(kind, some_bytes(rng.choice([n for n in range(7) if n + 2 != SIZE[kind]])))
    cells = plain(rng.choice(sorted(SIZE)))
    if case == "count":                                 # a wrong guard as well: the number of cells must decide
        cells = cells[:-rng.randint(1, 8)]
        cells[rng.randrange(len(cells) // 9 * 9)] ^= 1
        return cells
    if case == "guard":
        cells[rng.randrange(len(cells))] ^= 1
        return cells
    first = 9 * rng.randrange(len(cells) // 9)          # "check": two data bits of one byte, so all guards still fit
    for j in rng.sample(range(8), 2):
        cells[first + j] ^= 1
    return cells


def peers(w, txns):
    cases = list(CASES)
    w.rng.shuffle(cases)
    receipts = [k % 2 for k in range(len(txns))]
    w.rng.shuffle(receipts)
    plan = []
    for k, txn in enumerate(txns):
        cells = make_request(w.rng, cases[k], txn)
        reply, result = decide(cells, txn)
        plan.append({"cells": cells, "reply": reply,
                     "result": dict(result, receipt=None if reply is None else receipts[k])})
    w.log.update(plan=plan, begin={}, first={}, over={}, end={}, windows=[])
    return [clerk(w, len(txns)), controller(w, plan)]


def clerk(w, n):
    """Notes when each exchange was asked for, and gives up if RDY does not come."""
    for k in range(n):
        while w.txn < k:
            yield ("c", ("*",), None)
        w.log["begin"][k] = w.t
        if (yield from w.wait("RDY", 1, READY_MAX + GRACE)) is None:
            w.fail("exchange %d: RDY did not rise within %d ticks after transact was called" % (k, READY_MAX))


def put(w, tick, name, level):
    """The wire shows the level from this tick on. None lets it go."""
    yield from w.until(tick - 1)
    if level is None:
        w.release(name)
    else:
        w.drive(name, level)
    yield from w.until(tick)


def device_drives(w):
    return w.drives["LINE"][-1][1] is not None


def controller(w, plan):
    for k, p in enumerate(plan):
        yield from w.begun(k)
        yield from request(w, k, p)
        if p["reply"] is None:
            if device_drives(w) or (yield from w.edge("LINE", "rise", WATCH)) is not None:
                w.fail("exchange %d: the device drives LINE after a CHALK, which must not be answered" % k)
        else:
            yield from reply(w, k, p)
        yield from w.until(w.log["over"][k] + WATCH)
        w.log["end"][k] = w.t


def request(w, k, p):
    cells = p["cells"]
    ready = w.trace["RDY"][-1][0]                       # RDY is high now: the tick at which it rose
    rise = ready + w.span(200, 600, 2000)
    if k:
        rise = max(rise, w.log["over"][k - 1] + REST)
    w.log["first"][k] = rise
    yield from put(w, rise - w.span(40, 80, 160), "LINE", cells[0])
    for i in range(len(cells)):
        yield from put(w, rise, "CK", 1)
        fall = rise + w.span(44, 48, 56)
        yield from put(w, fall, "CK", 0)
        rise = fall + w.span(44, 48, 56)
        following = cells[i + 1] if i + 1 < len(cells) else None
        yield from put(w, fall + w.span(20, 24, 28), "LINE", following)
    yield from put(w, rise, "CK", 1)
    fall = rise + w.span(120, 140, 160)
    yield from put(w, fall, "CK", 0)
    w.log["over"][k] = fall


def reply(w, k, p):
    want = p["reply"]
    closed = w.log["over"][k]
    if device_drives(w):
        w.fail("exchange %d: the device drives LINE before the closing pulse of the request has ended" % k)
    lift = yield from w.edge("LINE", "rise", REPLY_MAX + GRACE + 1)
    if lift is None or lift > closed + REPLY_MAX + GRACE:
        w.fail("exchange %d: no reply within %d ticks after the closing pulse (LINE was not driven high)" % (k, REPLY_MAX))
    if lift < closed + REPLY_MIN - GRACE:
        w.fail("exchange %d: LINE was driven high %d ticks after the closing pulse, earlier than %d"
               % (k, lift - closed, REPLY_MIN))

    rise = lift + w.span(80, 120, 200)
    yield from w.until(rise - GRACE)
    if w.edges("LINE", lift + 1, rise - GRACE):
        w.fail("exchange %d: LINE did not stay high from the lift to the first clock of the reply" % k)
    bits = []
    for i in range(9 * len(want)):
        yield from put(w, rise, "CK", 1)
        fall = rise + w.span(44, 48, 56)
        yield from put(w, fall, "CK", 0)
        bits.append(w.level("LINE"))
        after = fall + w.span(44, 48, 56)
        yield from w.until(after - GRACE)
        if w.edges("LINE", rise + VALID_MAX + GRACE + 1, after - GRACE):
            w.fail("exchange %d: LINE changed later than %d ticks after the rise of CK in reply cell %d"
                   % (k, VALID_MAX, i))
        if i % 9 == 8:
            judge_byte(w, k, i // 9, bits[-9:], want)
        rise = after

    yield from put(w, rise, "CK", 1)
    w.log["windows"].append((k, lift, rise))
    yield from w.until(rise + LETGO_MAX + GRACE + 1)
    if device_drives(w):
        w.fail("exchange %d: the device did not release LINE within %d ticks after the closing pulse of the reply rose"
               % (k, LETGO_MAX))
    fall = rise + w.span(120, 140, 160)
    yield from put(w, rise + w.span(60, 70, 80), "LINE", p["result"]["receipt"])
    yield from put(w, fall, "CK", 0)
    w.log["over"][k] = fall
    yield from put(w, fall + w.span(20, 24, 28), "LINE", None)


def judge_byte(w, k, i, bits, want):
    got = value(bits)
    if got != want[i]:
        what = "first byte" if i == 0 else "check byte" if i == len(want) - 1 else "data byte %d" % i
        w.fail("exchange %d: the %s of the reply is 0x%02X, but 0x%02X is right" % (k, what, got, want[i]))
    if (sum(bits) + i) & 1:
        w.fail("exchange %d: the guard bit of reply byte %d is wrong" % (k, i))


# ---- after the run ----
def same(a, b):
    if type(a) is not type(b):
        return False
    if isinstance(a, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    return a == b


def check(w, txns, replies):
    log = w.log
    for k in range(len(txns)):
        if k not in log["end"]:
            w.fail("exchange %d did not take place completely (RDY did not call for it, or it was cut short)" % k)
    check_ready(w, len(txns))
    check_line(w)
    if len(replies) != len(txns):
        w.fail("transact returned %d times for %d exchanges" % (len(replies), len(txns)))
    for k, got in enumerate(replies):
        want = log["plan"][k]["result"]
        if type(got) is not dict:
            w.fail("exchange %d: transact did not return a dict" % k)
        if set(got) != set(want):
            w.fail("exchange %d: the returned dict does not have exactly the keys event, ticket, fields, receipt" % k)
        for key in ("event", "ticket", "fields", "receipt"):
            if not same(got[key], want[key]):
                w.fail("exchange %d: transact returned %r for %s, but %r is right" % (k, got[key], key, want[key]))


def check_ready(w, n):
    log = w.log
    if w.trace["RDY"][0][1] != 0:
        w.fail("exchange 0: RDY was not low after the setup")
    edges = w.edges("RDY")
    for k in range(n):
        if len(edges) < 2 * k + 2:
            w.fail("exchange %d: RDY did not rise once and fall once" % k)
        up, down = edges[2 * k][0], edges[2 * k + 1][0]
        if up < log["begin"][k] - GRACE:
            w.fail("exchange %d: RDY rose before transact was called" % k)
        if k and up < log["over"][k - 1] - GRACE:
            w.fail("exchange %d: RDY rose before the previous exchange was over" % k)
        if down < log["first"][k] - GRACE:
            w.fail("exchange %d: RDY fell before the first rise of CK" % k)
        if down > log["first"][k] + BUSY_MAX + GRACE:
            w.fail("exchange %d: RDY fell later than %d ticks after the first rise of CK" % (k, BUSY_MAX))
    if len(edges) > 2 * n:
        w.fail("after exchange %d: RDY changed although no further exchange was asked for" % (n - 1))


def check_line(w):
    drives = w.drives["LINE"]
    if drives[0][1] is not None:
        w.fail("exchange 0: the device drove LINE after its setup")
    for t, level in drives[1:]:
        near = [x for x in w.log["windows"] if x[1] - GRACE <= t <= x[2] + LETGO_MAX + GRACE]
        if not near:
            k = max([j for j, b in w.log["begin"].items() if b <= t], default=0)
            w.fail("exchange %d: the device drove LINE outside its reply" % k)
        if level is None and t < near[0][2] - GRACE:
            w.fail("exchange %d: the device let LINE go before the closing pulse of the reply" % near[0][0])
