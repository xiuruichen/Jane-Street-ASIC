"""OSTLER load (the device), built from sheet.md alone.

All ticks in this file are ticks on the wires. Two facts of the bench are hidden in at() and SEEN:
a level that is set at tick t is on the wire at t + 1, and an edge on the wire at tick t is seen at t + 3.
"""

SEEN = 3

LEASE, RETURN, OFFER, RECEIPT, SHUT = 1, 2, 4, 5, 6
TAKE, LEAVE, AGAIN = 1, 2, 4
WEIGHTS = (1, 3, 5, 7, 9, 11, 13)
SYMBOL = {(0, 1): 0, (1, 0): 1, (0, 0): 2, (1, 1): None}    # (LEFT, RIGHT) -> symbol


def setup(d):
    d.drive("BEAT", 0)
    d.release("LEFT")
    d.release("RIGHT")


# ---- digits and frames ----

def octal(value, digits):
    return [value >> 3 * i & 7 for i in reversed(range(digits))]


def number(digits):
    value = 0
    for x in digits:
        value = value * 8 + x
    return value


def check(start, digits):
    return 63 - (start + sum(w * x for w, x in zip(WEIGHTS, digits))) % 64


def symbols(digits):
    return [s for x in digits for s in divmod(x + 1, 3)]


def bid_symbols(txn):
    kind = LEASE if txn["op"] == "lease" else RETURN
    body = [kind, txn["port"]] + octal(txn["watts"], 3) + octal(txn["ticket"], 2)
    return [0, 0] + symbols(body + octal(check(21, body), 2))


def parse(syms, txn):
    """(kind, amount, ticket) of a good answer, None for a damaged one."""
    if None in syms:
        return None
    values = [3 * a + b for a, b in zip(syms[::2], syms[1::2])]
    if values[0] != 0 or 0 in values[1:]:
        return None
    digits = [v - 1 for v in values[1:]]
    if number(digits[7:]) != check(42, digits[:7]) or digits[1] != txn["port"]:
        return None
    # The sheet says that other kinds never occur undamaged; if one does, it is taken as damaged.
    if digits[0] not in ((OFFER, SHUT) if txn["op"] == "lease" else (RECEIPT, SHUT)):
        return None
    return digits[0], number(digits[2:5]), number(digits[5:7])


# ---- wires ----

def at(d, tick):
    """Wait so that a level set now changes the wire at this tick."""
    yield from d.until(tick - 1)


def between(d, lo, nominal, hi):
    """span() for a range whose ends depend on other times: the nominal value is kept inside."""
    return d.span(lo, min(max(nominal, lo), hi), hi)


def lanes(d, symbol):
    for name, low in (("LEFT", (0, 2)), ("RIGHT", (1, 2))):
        if symbol in low:
            d.drive(name, 0)
        else:
            d.release(name)


def send(d, syms, pull, rise):
    """Send a bid or verdict: first lane low at ``pull``, first rise at ``rise``. Returns the tick of the last fall."""
    yield from at(d, pull)
    lanes(d, syms[0])
    for i, symbol in enumerate(syms):
        yield from at(d, rise)
        d.drive("BEAT", 1)
        fall = rise + d.span(30, 40, 60)                            # T1
        if i + 1 < len(syms):
            rise_next = fall + d.span(30, 40, 60)                   # T2
            follow = syms[i + 1]
            swap = between(d, rise + 20, fall, rise_next - 10)      # T4, T3
        else:
            rise_next, follow = None, None
            swap = between(d, rise + 20, fall, fall + 30)           # T4, T6
        for tick, what in sorted([(fall, "fall"), (swap, "swap")]):
            yield from at(d, tick)
            if what == "fall":
                d.drive("BEAT", 0)
            else:
                lanes(d, follow)
        rise = rise_next
    yield from d.until(max(fall, swap))                             # both are on the wires now
    return fall


def listen(d, fall):
    """After a bid or AGAIN: ("nod" / "refusal", tick on the wire) or ("silence", None)."""
    # Our own release is seen at fall + 33 at the latest, the shelf's reaction at fall + 63 at the earliest.
    yield from d.until(fall + 45)
    end = fall + 620                                                # P1: 600, plus the lag and a margin
    while d.level("LEFT") and d.level("RIGHT"):
        if d.t >= end:
            return "silence", None
        yield from d.change(("LEFT", "RIGHT"), end - d.t)
    return ("refusal" if d.level("LEFT") else "nod"), d.t - SEEN


def read_answer(d, nod):
    """Twenty beats. Returns the symbols and the tick of the last fall."""
    syms = []
    rise = nod + d.span(60, 150, 300)                               # T7
    for _ in range(20):
        yield from at(d, rise)
        d.drive("BEAT", 1)
        yield from d.until(rise + SEEN)                             # the lanes as they were at the rise
        syms.append(SYMBOL[d.level("LEFT"), d.level("RIGHT")])
        fall = rise + d.span(30, 40, 60)                            # T1
        yield from at(d, fall)
        d.drive("BEAT", 0)
        rise = fall + d.span(30, 40, 60)                            # T2
    yield from d.until(fall)
    return syms, fall


def send_verdict(d, v, fall):
    """``fall``: last fall of the answer. Returns the last fall of the verdict."""
    rise = fall + d.span(60, 105, 150)                              # T8
    pull = between(d, max(fall + 24, rise - 100), rise - 40, rise - 10)     # T9, T5
    return (yield from send(d, symbols([v, 7 - v]), pull, rise))


# ---- the exchange ----

def transact(d, txn, k):
    bid = bid_symbols(txn)
    bids = agains = 0

    def over(tick, status, amount=None, ticket=None):
        d.mem["over"] = tick
        return {"status": status, "amount": amount, "ticket": ticket, "bids": bids, "agains": agains}

    # Step 1: up to three bids
    lead = d.span(10, 40, 100)                                      # T5
    rise = max(d.t + d.span(1, 20, 400) + lead,                     # T13, far below its limit
               d.mem.get("over", -200) + 200)                       # T12
    while True:
        fall = yield from send(d, bid, rise - lead, rise)
        bids += 1
        what, tick = yield from listen(d, fall)
        if what == "nod":
            break
        if what == "refusal":
            yield from d.wait("RIGHT", 1)
            end = d.t - SEEN
            if bids == 3:
                return over(end, "refused")
            rise = end + d.span(200, 350, 500)                      # T10
        else:
            if bids == 3:
                yield from d.until(fall + 800)
                return over(fall + 800, "silent")
            rise = fall + d.span(800, 950, 1100)                    # T11
        lead = d.span(10, 40, 100)                                  # T5

    # Steps 2 and 3: up to three answers
    while True:
        syms, fall = yield from read_answer(d, tick)
        good = parse(syms, txn)
        if good:
            kind, amount, ticket = good
            if kind == RECEIPT:
                return over(fall, "returned", amount, ticket)
            if kind == SHUT:
                return over(fall, "shut", amount, ticket)
            take = amount >= txn["floor"]
            fall = yield from send_verdict(d, TAKE if take else LEAVE, fall)
            return over(fall, "taken" if take else "left", amount, ticket)
        if agains == 2:
            fall = yield from send_verdict(d, LEAVE, fall)
            return over(fall, "garbled")
        fall = yield from send_verdict(d, AGAIN, fall)
        agains += 1
        what, tick = yield from listen(d, fall)
        if what != "nod":                                           # the sheet rules this out; do not hang
            yield from d.until(fall + 800)
            return over(fall + 800, "garbled")
