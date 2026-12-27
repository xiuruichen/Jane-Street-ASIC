"""Trefoil caddy (the device), built from sheet.md alone."""

LAG = 3             # the device sees an edge this many ticks after it happened
OUT = 1             # a level it drives is on the wire this many ticks later

SPANS = {"S": (40, 48, 56), "M": (72, 80, 88), "L": (104, 112, 120), "K": (164, 176, 188)}
FORWARD = {"S": "M", "M": "L", "L": "S"}        # bit 0
BACKWARD = {"S": "L", "L": "M", "M": "S"}       # bit 1

COUNT, DRAW, SURVEY, NOTICE = 3, 5, 9, 14
DATA_BITS = {COUNT: 10, DRAW: 22, SURVEY: 8, NOTICE: 24}
OK, REFUSED = 10, 6


def classify(ticks):
    """Limits lie midway between the ranges of the coding table."""
    if ticks < 64:
        return "S"
    if ticks < 96:
        return "M"
    if ticks < 142:
        return "L"
    return "K"


def check_bits(data):
    a = [sum(data[j::3]) % 2 for j in range(3)]
    b = [1 - sum(v for i, v in enumerate(data) if i // 3 % 4 == j) % 2 for j in range(4)]
    return a + b


def number(bits):
    return sum(v << i for i, v in enumerate(bits))


def pack(*fields):
    """(value, width) pairs to bits, each field least significant bit first."""
    return [value >> i & 1 for value, width in fields for i in range(width)]


def decode(symbols):
    """Data bits of a frame, or None if it is damaged."""
    bits, before = [], "M"
    for s in symbols:
        if s == before:
            return None
        bits.append(0 if s == FORWARD[before] else 1)
        before = s
    data, check = bits[:-7], bits[-7:]
    return data if check == check_bits(data) else None


def encode(data):
    symbols, before = ["K"], "M"
    for bit in data + check_bits(data):
        before = BACKWARD[before] if bit else FORWARD[before]
        symbols.append(before)
    return symbols + ["K"]


def decide(data, txn):
    """Returns (data bits of the reply or None, return value of transact)."""
    def refuse(tag, reason, detail):
        return (pack((REFUSED, 4), (tag, 4), (reason, 4), (detail, 12)),
                {"event": "refused", "tag": tag, "reason": reason, "detail": detail})

    if data is None:
        return refuse(0, 1, 0)
    kind, tag = number(data[:4]), number(data[4:8])
    if kind not in DATA_BITS:
        return refuse(tag, 2, kind)
    if len(data) != DATA_BITS[kind]:
        return refuse(tag, 3, len(data))

    if kind == NOTICE:
        return None, {"event": "notice", "tag": tag, "note": number(data[8:24])}
    if kind == SURVEY:
        fields = [(OK, 4), (tag, 4), (txn["lot"], 16)] + [(s, 12) for s in txn["stock"]]
        return pack(*fields), {"event": "survey", "tag": tag}

    slot = number(data[8:10])
    left = txn["stock"][slot]
    result = {"event": "count", "tag": tag, "slot": slot}
    if kind == DRAW:
        amount = number(data[10:22])
        if amount > left:
            return refuse(tag, 4, left)
        left -= amount
        result = {"event": "draw", "tag": tag, "slot": slot, "amount": amount}
    result["left"] = left
    return pack((OK, 4), (tag, 4), (left, 12)), result


def drive_at(d, name, level, tick):
    """Makes the edge appear on the wire at this tick, or as soon as possible after it."""
    yield from d.until(tick - OUT)
    d.drive(name, level)


def release_ready(d):
    rise = (yield from d.edge("ASK", "rise")) - LAG
    yield from drive_at(d, "RDY", 0, rise + d.span(0, 100, 400))


def receive(d):
    """Returns the symbols between the marks and the tick of the falling edge that ends the request."""
    last = yield from d.edge("ASK", "rise")
    symbols = []
    while len(symbols) < 2 or symbols[-1] != "K":
        now = yield from d.edge("ASK")
        symbols.append(classify(now - last))
        last = now
    return symbols[1:-1], last - LAG


def send(d, symbols, tick):
    """Sends a frame whose first rising edge is at this tick."""
    level = 1
    yield from drive_at(d, "TELL", level, tick)
    for s in symbols:
        tick += d.span(*SPANS[s])
        level ^= 1
        yield from drive_at(d, "TELL", level, tick)
    yield from d.sleep(OUT + 1)         # the last falling edge is on the wire before transact returns


def setup(d):
    d.drive("TELL", 0)
    d.drive("RDY", 0)


def transact(d, txn, k):
    d.spawn(release_ready(d))
    d.drive("RDY", 1)
    symbols, end = yield from receive(d)
    reply, result = decide(decode(symbols), txn)
    if reply is not None:
        yield from send(d, encode(reply), end + d.span(30, 90, 150))
    return result
