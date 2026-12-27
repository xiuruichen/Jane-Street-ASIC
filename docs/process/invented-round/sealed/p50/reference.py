"""A correct OSTLER device (the load), with planted faults."""

FAULTS = {
    "bad_check": "check digit",
    "late_verdict": "within 150 ticks",
    "slow_beat": "stayed high",
    "digits_reversed": "watts digit",
    "lanes_swapped": "fence",
    "last_left_out": "no bid",
    "answers_final": "must not be answered",
    "wrong_return": "transact returned",
    "two_bids_only": "bid 3",
    "four_bids": "only 3 bids",
    "ignores_floor": "expected LEAVE",
    "ignores_port": "verdict",
    "lanes_held": "not released",
    "returns_early": "before the exchange was over",
    "return_ignores_shut": "for status",
    "return_third_again": "expected LEAVE",
}

LAG = 3
TAKE, LEAVE, AGAIN = 1, 2, 4
OFFER, RECEIPT, SHUT = 4, 5, 6


def setup(d):
    d.drive("BEAT", 0)
    d.release("LEFT")
    d.release("RIGHT")


def octal(value, n):
    return [(value >> (3 * i)) & 7 for i in reversed(range(n))]


def check_of(digits, start):
    return 63 - (start + sum((2 * i + 1) * v for i, v in enumerate(digits))) % 64


def to_symbols(digits):
    out = []
    for v in digits:
        out += [(v + 1) // 3, (v + 1) % 3]
    return out


def put(d, symbol):
    if d.fault == "lanes_swapped" and symbol in (0, 1):
        symbol = 1 - symbol
    for lane, users in (("LEFT", (0, 2)), ("RIGHT", (1, 2))):
        if symbol in users:
            d.drive(lane, 0)
        else:
            d.release(lane)


def high(d):
    return 80 if d.fault == "slow_beat" else d.span(32, 40, 58)


def send(d, symbols, first):
    """First rise of BEAT on the wire at tick ``first``. Returns the tick of the last fall on the wire."""
    yield from d.until(first - 41)
    put(d, symbols[0])
    yield from d.until(first - 1)
    for i in range(len(symbols)):
        if i:
            yield from d.sleep(d.span(32, 40, 58))
        d.drive("BEAT", 1)
        yield from d.sleep(high(d))
        d.drive("BEAT", 0)
        if i + 1 < len(symbols):
            put(d, symbols[i + 1])
    fall = d.t + 1
    if d.fault == "lanes_held":
        yield from d.sleep(50)
    put(d, None)
    return fall


def listen(d, fall):
    """Returns "nod", "refused" or "silent", and the tick at which the lane fell."""
    yield from d.until(fall + 24)
    end = fall + 700
    while True:
        if not d.level("LEFT"):
            return "nod", d.t - LAG
        if not d.level("RIGHT"):
            return "refused", d.t - LAG
        if d.t >= end:
            return "silent", d.t
        yield from d.change(("LEFT", "RIGHT"), end - d.t)


def receive(d, nod):
    """Clocks in the 20 symbols of an answer. Returns them and the tick of the last fall on the wire."""
    symbols = []
    yield from d.until(nod + d.span(66, 150, 290))
    for i in range(20):
        if i:
            yield from d.sleep(d.span(32, 40, 58))
        symbols.append({(0, 1): 0, (1, 0): 1, (0, 0): 2, (1, 1): None}[d.level("LEFT"), d.level("RIGHT")])
        d.drive("BEAT", 1)
        yield from d.sleep(high(d))
        d.drive("BEAT", 0)
    return symbols, d.t + 1


def decode(d, symbols, port):
    """Returns (kind, amount, ticket), or None if the answer is damaged."""
    if None in symbols:
        return None
    v = [3 * a + b - 1 for a, b in zip(symbols[::2], symbols[1::2])]
    if v[0] != -1 or min(v[1:]) < 0:
        return None
    if 8 * v[8] + v[9] != check_of(v[1:8], 42):
        return None
    if v[2] != port and d.fault != "ignores_port":
        return None
    return v[1], 64 * v[3] + 8 * v[4] + v[5], 8 * v[6] + v[7]


def transact(d, txn, k):
    def result(status, amount=None, ticket=None):
        shown = bids + 1 if d.fault == "wrong_return" else bids
        return {"status": status, "amount": amount, "ticket": ticket, "bids": shown, "agains": agains}

    bids = agains = 0
    if d.fault == "last_left_out" and k == 9:
        return result("silent")

    watts = octal(txn["watts"], 3)
    if d.fault == "digits_reversed":
        watts.reverse()
    digits = [1 if txn["op"] == "lease" else 2, txn["port"]] + watts + octal(txn["ticket"], 2)
    c = check_of(digits, 21)
    if d.fault == "bad_check":
        c = (c + 1) % 64
    bid = [0, 0] + to_symbols(digits + octal(c, 2))

    most = {"two_bids_only": 2, "four_bids": 4}.get(d.fault, 3)
    first = d.t + (1000 if d.fault == "returns_early" else 60)     # that fault may still be sending a verdict
    while True:
        bids += 1
        fall = yield from send(d, bid, first)
        got, when = yield from listen(d, fall)
        if got == "nod":
            break
        if got == "refused":
            yield from d.wait("RIGHT", 1)
            first = d.t - LAG + d.span(206, 350, 490)
        else:
            first = fall + d.span(808, 950, 1090)
        if bids == most:
            if got == "silent":
                yield from d.until(fall + 808)
            return result(got)

    while True:
        symbols, fall = yield from receive(d, when)
        answer = decode(d, symbols, txn["port"])
        if answer is None:
            stubborn = d.fault == "return_third_again" and txn["op"] == "return"
            verdict = AGAIN if agains < 2 or stubborn else LEAVE
            reply = result("garbled")
        else:
            kind, amount, ticket = answer
            if kind == OFFER:
                enough = amount >= txn["floor"] or d.fault == "ignores_floor"
                verdict = TAKE if enough else LEAVE
                reply = result("taken" if enough else "left", amount, ticket)
            else:
                blind = d.fault == "return_ignores_shut" and txn["op"] == "return"
                reply = result("returned" if kind == RECEIPT or blind else "shut", amount, ticket)
                if d.fault != "answers_final":
                    return reply
                verdict = LEAVE
        wait = 220 if d.fault == "late_verdict" else d.span(68, 105, 144)
        sending = send(d, to_symbols([verdict, 7 - verdict]), fall + wait)
        if d.fault == "returns_early" and verdict != AGAIN:
            d.spawn(sending)
            return reply
        fall = yield from sending
        if verdict != AGAIN:
            return reply
        agains += 1
        got, when = yield from listen(d, fall)      # after AGAIN the shelf always nods
