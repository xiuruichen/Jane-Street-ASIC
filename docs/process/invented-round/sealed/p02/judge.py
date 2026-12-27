"""Test for a TALLYRUN device. The peer here is the dispensing controller."""

WIRES = {"LINE": "od", "RDY": "out"}
IDLE = {}
READY = "RDY"
MAX_TICKS = 1_010_000       # the 1,000,000 ticks of the sheet, and room for TAIL
TAIL = 3000

GRACE = 2
READY_LIMIT = 50_000
CASES = ("ask", "grant", "short", "peek", "value", "label", "shout", "kind", "length", "check", "overlong", "cut")
GOOD = ("ask", "grant", "peek", "label", "shout")
ASK, DRAW, PEEK, LABEL, SHOUT, REFUSED, FAULT = 1, 2, 3, 4, 5, 6, 7


def transactions(rng):
    txns = []
    for _ in CASES:
        stock = rng.randint(300, 60000)
        while stock % 256 == stock // 256:              # both bytes alike would hide a wrong byte order
            stock = rng.randint(300, 60000)
        txns.append({"stock": stock, "grade": rng.randint(0, 255), "page": [rng.randint(0, 255) for _ in range(8)]})
    return txns


# ---- the rules of the sheet ----
def frame(seed, kind, tag, payload):
    body = [kind + 8 * len(payload) + 64 * tag] + list(payload)
    return body + [check_byte(seed, body)]


def check_byte(seed, body):
    t = seed
    for b in body:
        t = (3 * t + b) % 256
    return 255 - t


def to_digits(data):
    return [(b >> s) & 3 for b in data for s in (0, 2, 4, 6)]


def to_bytes(digits):
    return [sum(d << (2 * j) for j, d in enumerate(digits[i:i + 4])) for i in range(0, len(digits), 4)]


def fault(code):
    return frame(165, FAULT, 0, [code]), {"result": "fault", "tag": None, "value": code}


def decide(msg, txn):
    """Right reply (or None) and right return value for a complete request."""
    if check_byte(90, msg[:-1]) != msg[-1]:
        return fault(1)
    kind, tag, p = msg[0] & 7, msg[0] >> 6, msg[1:-1]
    n = len(p)

    def refuse(reason):
        return frame(165, REFUSED, tag, [reason]), {"result": "refused", "tag": tag, "value": reason}

    def good(payload, result, value):
        return frame(165, kind, tag, payload), {"result": result, "tag": tag, "value": value}

    if kind not in (ASK, DRAW, PEEK, LABEL, SHOUT):
        return refuse(1)
    if not {ASK: n == 0, DRAW: n == 2, PEEK: n == 2, LABEL: n >= 1, SHOUT: n == 1}[kind]:
        return refuse(2)
    if kind == ASK:
        return good([txn["stock"] % 256, txn["stock"] // 256, txn["grade"]], "status", None)
    if kind == DRAW:
        amount = p[0] + 256 * p[1]
        if amount == 0:
            return refuse(3)
        if amount > txn["stock"]:
            return refuse(4)
        left = txn["stock"] - amount
        return good([left % 256, left // 256], "grant", amount)
    if kind == PEEK:
        first, count = p
        if not 1 <= count <= 7 or first + count > 8:
            return refuse(3)
        return good(txn["page"][first:first + count], "data", [first, count])
    if kind == LABEL:
        return good([sum(p) % 256], "label", list(p))
    return None, {"result": "shout", "tag": tag, "value": p[0]}


# ---- requests of the peer ----
def some(rng, n):
    return [rng.randint(0, 255) for _ in range(n)]


def content(case, txn, rng):
    """Kind and payload of an undamaged request."""
    stock = txn["stock"]
    if case == "ask":
        return ASK, []
    if case == "grant":
        amount = stock if rng.random() < 0.3 else rng.randint(1, stock)
        return DRAW, [amount % 256, amount // 256]
    if case == "short":
        amount = stock + 1 if rng.random() < 0.5 else rng.randint(stock + 1, 65535)
        return DRAW, [amount % 256, amount // 256]
    if case == "peek":
        count = rng.randint(1, 7)
        return PEEK, [rng.randint(0, 8 - count), count]
    if case == "value":
        count = rng.randint(1, 7)
        return rng.choice([(DRAW, [0, 0]), (PEEK, [rng.randint(0, 7), 0]), (PEEK, [0, 8]),
                           (PEEK, [9 - count, count]), (PEEK, [rng.randint(9 - count, 255), count])])
    if case == "label":
        return LABEL, some(rng, rng.randint(1, 7))
    if case == "shout":
        return SHOUT, some(rng, 1)
    if case == "kind":
        return rng.choice([0, 6, 7]), some(rng, rng.randint(0, 7))
    kind, n = rng.choice([(ASK, rng.randint(1, 7)), (DRAW, rng.choice([0, 1, 3, 4, 5, 6, 7])),
                          (PEEK, rng.choice([0, 1, 3, 4, 5, 6, 7])), (LABEL, 0),
                          (SHOUT, rng.choice([0, 2, 3, 4, 5, 6, 7]))])
    return kind, some(rng, n)


def prepare(case, txn, rng):
    """Digits to send, index of an overlong run (or None), right reply, right return value, broken or not."""
    damaged = case in ("check", "overlong", "cut")
    kind, payload = content(rng.choice(GOOD) if damaged else case, txn, rng)
    digits = to_digits(frame(90, kind, rng.randrange(4), payload))
    if case == "overlong":
        if rng.random() < 0.5:                          # overlong and cut short as well: still code 2
            i = rng.randrange(1, len(digits) - 2, 2)
            return (digits[:rng.randrange(i + 1, len(digits), 2)], i) + fault(2) + (True,)
        return (digits, rng.randrange(1, len(digits), 2)) + fault(2) + (True,)
    if case == "cut":
        return (digits[:rng.randrange(0, len(digits), 2)], None) + fault(3) + (True,)
    if case == "check":                                 # one digit changes, but none that holds the length
        i = rng.choice([0] + list(range(3, len(digits))))
        digits[i] = (digits[i] + rng.randint(1, 3)) % 4
    return (digits, None) + decide(to_bytes(digits), txn) + (False,)


# ---- the peer ----
def peers(w, txns):
    w.log.update(begin=[], done=[], right=[], windows=[], returned={})
    return [watch_ready(w, txns), controller(w, txns)]


def watch_ready(w, txns):
    for k in range(len(txns)):
        while w.txn < k:
            yield ("c", ("*",), None)
        w.log["begin"].append(w.t)
        t = yield from w.wait("RDY", 1, READY_LIMIT + GRACE)
        if t is None:
            w.fail("exchange %d: RDY did not go high within %d ticks after transact was called" % (k, READY_LIMIT))
        if w.txn > k:
            w.fail("exchange %d: never took place, RDY did not go high for it" % k)


def controller(w, txns):
    cases = list(CASES)
    w.rng.shuffle(cases)
    for k, txn in enumerate(txns):
        digits, overlong, reply, right, broken = prepare(cases[k], txn, w.rng)
        w.log["right"].append(right)
        yield from w.begun(k)
        yield from w.sleep(w.span(100, 500, 1500))
        end = yield from request(w, k, digits, overlong)
        if reply is None:
            t = yield from w.edge("LINE", "fall", 1500)
            if t is not None:
                w.fail("exchange %d: LINE went low %d ticks after a SHOUT, which must not be answered" % (k, t - end))
        else:
            yield from answer(w, k, end, reply, broken)
        w.log["done"].append(k)


def request(w, k, digits, overlong):
    """Sends a request and returns the tick of its last rising edge."""
    if not w.level("LINE"):
        w.fail("exchange %d: the device holds LINE low before the request" % k)
    if not w.level("RDY"):
        w.fail("exchange %d: RDY went low before the peer had started the exchange" % k)
    start = w.t + 1
    w.drive("LINE", 0)
    yield from w.sleep(w.span(380, 400, 420))
    w.release("LINE")
    moves = w.edges("RDY", start)
    if not moves or moves[0][0] > start + 300 + GRACE:
        w.fail("exchange %d: RDY did not go low within 300 ticks after the first falling edge of LINE" % k)
    for i, d in enumerate(digits):
        length = 60 + 40 * d
        yield from w.sleep(w.span(260, 290, 320) if i == overlong else w.span(length - 8, length, length + 8))
        if i % 2:
            w.release("LINE")
        else:
            w.drive("LINE", 0)
    end = w.t + 1
    yield from w.sleep(1)
    if any(v == 0 and t >= start for t, v in w.drives["LINE"]):
        w.fail("exchange %d: the device pulled LINE low while the request was still being sent" % k)
    if len(w.edges("RDY", start)) > 1:
        w.fail("exchange %d: RDY went high again during the exchange" % k)
    if w.done >= k:
        w.fail("exchange %d: transact returned before the request was over" % k)
    return end


def watch_return(w, k):
    """Notes the tick at which transact returned for exchange k, as long as the peer listens to the reply."""
    while w.done < k:
        if k in w.log["done"]:
            return
        yield from w.sleep(1)
    w.log["returned"][k] = w.t


def not_returned(w, k, edge):
    """The reply still has an edge at this tick, so transact must not have returned before it."""
    if w.log["returned"].get(k, edge) < edge - GRACE:
        w.fail("exchange %d: transact returned before the reply was over" % k)


def answer(w, k, end, right, broken):
    """Receives the reply and compares it with the right one."""
    w.add_peer(watch_return(w, k))
    lo, hi = (380, 460) if broken else (70, 140)
    what = "broken" if broken else "complete"
    first = yield from w.edge("LINE", "fall", end + hi + GRACE - w.t)
    if first is None:
        w.fail("exchange %d: no reply began within %d ticks after the end of a %s request" % (k, hi, what))
    if first < end + lo - GRACE:
        w.fail("exchange %d: the reply began too early, %d ticks after the end of a %s request (at least %d)"
               % (k, first - end, what, lo))
    last = yield from w.edge("LINE", "rise", 400)
    if last is None:
        w.fail("exchange %d: the mark of the reply lasts more than 400 ticks (at most 272)" % k)
    not_returned(w, k, last)
    if not 248 - GRACE <= last - first <= 272 + GRACE:
        w.fail("exchange %d: the mark of the reply lasts %d ticks (248 to 272)" % (k, last - first))
    runs = []
    while True:
        low = yield from w.edge("LINE", "fall", 300)
        if low is None:
            break
        rise = yield from w.edge("LINE", "rise", 400)
        if rise is None:
            w.fail("exchange %d: the device holds LINE low for more than 400 ticks in its reply" % k)
        not_returned(w, k, rise)
        runs += [low - last, rise - low]
        last = rise
        if len(runs) > 80:
            w.fail("exchange %d: the reply does not end" % k)
    w.log["windows"].append((first, last))
    digits = []
    for i, length in enumerate(runs):
        d = min(3, max(0, round((length - 60) / 40)))
        if abs(length - 60 - 40 * d) > 8 + GRACE:
            w.fail("exchange %d: run %d after the mark of the reply lasts %d ticks, which fits no digit"
                   % (k, i + 1, length))
        digits.append(d)
    if len(runs) != 4 * len(right):
        w.fail("exchange %d: the reply has %d runs after its mark, but %d are right" % (k, len(runs), 4 * len(right)))
    got = to_bytes(digits)
    if got[:-1] == right[:-1] and got != right:
        w.fail("exchange %d: the check byte of the reply is %d, but %d is right" % (k, got[-1], right[-1]))
    if got != right:
        w.fail("exchange %d: the reply carries the bytes %s, but %s are right" % (k, got, right))


# ---- after the run ----
def check(w, txns, replies):
    n = len(txns)
    if len(w.log["done"]) < n:
        w.fail("exchange %d: never took place or was not finished on the wires" % len(w.log["done"]))
    if w.trace["RDY"][0][1] != 0:
        w.fail("before exchange 0: RDY is not low after the setup")
    moves = w.edges("RDY")
    if len(moves) != 2 * n:
        w.fail("all exchanges: RDY has %d edges, but one rise and one fall per exchange are right" % len(moves))
    for k in range(n):
        if moves[2 * k][0] < w.log["begin"][k] - 2 - GRACE:
            w.fail("exchange %d: RDY went high before transact was called for it" % k)
    for t, v in w.drives["LINE"]:
        if v == 0 and not any(a - 4 <= t <= b for a, b in w.log["windows"]):
            w.fail("at tick %d: the device pulled LINE low although it had no reply to send" % t)
    if len(replies) != n:
        w.fail("all exchanges: %d results were returned, but %d are right" % (len(replies), n))
    for k, right in enumerate(w.log["right"]):
        if replies[k] != right:
            w.fail("exchange %d: transact returned %r, but %r is right" % (k, replies[k], right))
