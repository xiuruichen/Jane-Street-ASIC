"""Triptych head link: the device (one positioning head), built from sheet.md alone."""

ASK = ("ASK0", "ASK1", "ASK2")
SAY = ("SAY0", "SAY1", "SAY2")

DIGIT = (3, 6, 5, 7)                    # flip pattern of the digits 0 to 3
VALUE = {f: v for v, f in enumerate(DIGIT)}
OPEN, JOIN, CLOSE = 1, 2, 4

LAG = 3                                 # the device sees an edge this many ticks late
OUT = 1                                 # a level driven at tick t is on the wire at t + 1
SETTLE = 8                              # controller skew is at most 4, the next symbol is at least 50 away

REFUSED = 14
ALL = 15


# ---------------------------------------------------------------- coding

def rotl(v, n):
    return ((v << n) | (v >> (8 - n))) & 0xFF


def check(data, p, q):
    for b in data:
        p = rotl(p ^ b, 3)
        q = rotl((q + p) & 0xFF, 1)
    return p, q


def digits(data):
    return [DIGIT[(b >> s) & 3] for b in data for s in (0, 2, 4, 6)]


def undigits(flips):
    """Bytes of a list of flip patterns, or None if one of them is not a digit."""
    if len(flips) % 4 or any(f not in VALUE for f in flips):
        return None
    v = [VALUE[f] for f in flips]
    return [v[i] | v[i + 1] << 2 | v[i + 2] << 4 | v[i + 3] << 6 for i in range(0, len(v), 4)]


def parse(s):
    """(header, payload, P, Q) of an undamaged request, or None."""
    if len(s) < 20 or s[0] != OPEN or s[9] != JOIN or s[-1] != CLOSE:
        return None
    header = undigits(s[1:9])
    if header is None:
        return None
    count = header[1] >> 4
    if count > 9 or len(s) != 20 + 4 * count:
        return None
    end = 10 + 4 * count
    payload, got = undigits(s[10:end]), undigits(s[end + 1:end + 9])
    if s[end] != JOIN or payload is None or got is None:
        return None
    p, q = check(header + payload, 0x5A, 0xC3)
    return (header, payload, p, q) if got == [p, q] else None


# ---------------------------------------------------------------- wires

def state(d):
    return sum(d.level(n) << i for i, n in enumerate(ASK))


def drop_ready(d, tick):
    yield from d.until(tick)
    d.drive("RDY", 0)


def receive(d, first):
    """One message: (flip patterns, tick at which its last edge was seen). Ends with CLOSE or by silence."""
    flips, last, before = [], None, state(d)
    quiet = d.span(100, 200, 500)
    while True:
        left = None if last is None else last - LAG + quiet - d.t
        if (yield from d.change(ASK, left)) is None:
            return flips, last                          # broken off
        start = last = d.t
        if first and not flips:
            d.spawn(drop_ready(d, start - LAG + d.span(0, 100, 400) - OUT))
        while d.t < start + SETTLE:                     # collect the other wires of this symbol
            if (yield from d.change(ASK, start + SETTLE - d.t)) is not None:
                last = d.t
        now = state(d)
        flips.append(now ^ before)
        before = now
        if flips[-1] == CLOSE:
            return flips, last


def send(d, flips, start):
    """Send symbols on SAY; the first edge of the first one is on the wire at tick ``start``."""
    for flip in flips:
        wires = [i for i in range(3) if flip >> i & 1]
        lead = d.span(0, 0, len(wires) - 1)             # this wire marks the start, the others may lag behind
        plan = sorted((0 if j == lead else d.span(0, 0, 6), i) for j, i in enumerate(wires))
        for offset, i in plan:
            yield from d.until(start + offset - OUT)
            d.mem["say"] ^= 1 << i
            d.drive(SAY[i], d.mem["say"] >> i & 1)
        start += d.span(50, 60, 75)
    yield from d.sleep(OUT + 1)                         # let the CLOSE edge reach the wire


# ---------------------------------------------------------------- requests

def low_high(v):
    return [v & 0xFF, v >> 8 & 0xFF]


def carry_out(book, txn, kind, data):
    """(reason, reply payload). Reason 0: carried out. A refused request changes nothing."""
    n = len(data)
    fits = {1: n == 0, 2: n == 3, 3: 2 <= n <= 9, 4: n == 2, 5: n == 0}
    if not fits.get(kind, False):
        return 1, [1]
    if kind == 1:
        return 0, low_high(txn["position"]) + [txn["temperature"] & 0xFF, txn["flags"]]
    if kind == 2:
        target = data[0] | data[1] << 8
        if not txn["low"] <= target <= txn["high"]:
            return 2, [2]
        return 0, low_high(abs(target - txn["position"]))
    if kind == 3:
        place, new = data[0], data[1:]
        if place + len(new) > 16:
            return 3, [3]
        old = book[place]
        book[place:place + len(new)] = new
        return 0, [old]
    if kind == 4:
        place, size = data
        if not 1 <= size <= 8 or place + size > 16:
            return 3, [3]
        return 0, book[place:place + size]
    return 0, low_high(txn["position"])


# ---------------------------------------------------------------- interface of softbench.py

def setup(d):
    for n in SAY + ("RDY",):
        d.drive(n, 0)
    d.mem["say"] = 0
    d.mem["book"] = [0] * 16


def transact(d, txn, k):
    damaged = foreign = 0
    first = True
    d.drive("RDY", 1)
    while True:
        flips, last = yield from receive(d, first)
        first = False
        message = parse(flips)
        if message is None:
            damaged += 1
            continue
        header, data, p, q = message
        kind, head = header[0] >> 4, header[0] & 15
        if head not in (txn["head"], ALL):
            foreign += 1
            continue
        break

    tag = header[1] & 15
    refused, payload = carry_out(d.mem["book"], txn, kind, data)
    if head != ALL:
        answer = [(REFUSED if refused else kind) << 4 | txn["head"], len(payload) << 4 | tag]
        p, q = check(answer + payload, p, q)
        out = [OPEN] + digits(answer) + [JOIN] + digits(payload) + [JOIN] + digits([p, q]) + [CLOSE]
        yield from send(d, out, last - LAG + d.span(40, 95, 150))
    return {"kind": kind, "tag": tag, "to_all": int(head == ALL), "data": data,
            "refused": refused, "damaged": damaged, "foreign": foreign}
