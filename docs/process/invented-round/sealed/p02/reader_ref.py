"""TALLYRUN device, built from sheet.md alone.

Timing convention: every tick kept in a variable is the tick at which an edge is on the wire. The device sees an edge
SEEN ticks after that, and what it drives at tick t is on the wire at t + 1. See at_wire().
"""

SEEN = 3            # an edge at tick T is seen at T + 3
OVERLONG = 224      # low runs from here on are overlong (longest digit: 188, shortest overlong run: 260)
SILENCE = 300       # LINE high for this long: the request is over

ASK, DRAW, PEEK, LABEL, SHOUT, REFUSED, FAULT = 1, 2, 3, 4, 5, 6, 7
LENGTHS = {ASK: (0, 0), DRAW: (2, 2), PEEK: (2, 2), LABEL: (1, 7), SHOUT: (1, 1)}


def setup(d):
    d.drive("RDY", 0)
    d.release("LINE")


def at_wire(d, tick):
    """Wait so that a drive or release made right afterwards is on the wire at ``tick``."""
    yield from d.until(tick - 1)


def check_byte(start, data):
    t = start
    for b in data:
        t = (3 * t + b) % 256
    return 255 - t


def digit(length):
    return max(0, min(3, (length - 40) // 40))      # limits half way between the nominal lengths


def to_bytes(digits):
    return [digits[i] | digits[i + 1] << 2 | digits[i + 2] << 4 | digits[i + 3] << 6
            for i in range(0, len(digits) - 3, 4)]


def receive(d):
    """Receive one request. Returns (bytes, None) or (None, fault code), and the tick of its last rising edge."""
    start = (yield from d.edge("LINE", "fall")) - SEEN
    # The mark lasts at least 380 ticks, so RDY (at most 300) can be finished before its end is awaited.
    yield from at_wire(d, start + d.span(SEEN + 1, 150, 300))
    d.drive("RDY", 0)
    rise = (yield from d.edge("LINE", "rise")) - SEEN

    digits, overlong = [], False
    while True:
        seen = yield from d.edge("LINE", "fall", SILENCE)
        if seen is None:
            return None, 2 if overlong else 3, rise
        fall = seen - SEEN
        high = fall - rise
        rise = (yield from d.edge("LINE", "rise")) - SEEN
        low = rise - fall
        if low >= OVERLONG:
            overlong = True
        if overlong:
            continue                                # only the silence at the end matters now
        digits += [digit(high), digit(low)]
        if len(digits) >= 4:
            n = to_bytes(digits[:4])[0] >> 3 & 7
            if len(digits) == 4 * (n + 2):
                return to_bytes(digits), None, rise


def send(d, start, kind, tag, payload):
    """Send a reply whose mark begins at tick ``start``. Returns when its last edge is over."""
    data = [kind | len(payload) << 3 | tag << 6] + list(payload)
    data.append(check_byte(165, data))
    yield from at_wire(d, start)
    d.drive("LINE", 0)
    edge = start + d.span(248, 260, 272)
    yield from at_wire(d, edge)
    d.release("LINE")
    high = True                                     # the run that has just begun
    for b in data:
        for shift in (0, 2, 4, 6):
            v = b >> shift & 3
            edge += d.span(52 + 40 * v, 60 + 40 * v, 68 + 40 * v)
            yield from at_wire(d, edge)
            if high:
                d.drive("LINE", 0)
            else:
                d.release("LINE")
            high = not high
    yield from d.wait("LINE", 1)


def decide(txn, data):
    """Section 7, complete requests. Returns (kind, tag, payload, answer for the user); kind None: no reply."""
    if check_byte(90, data[:-1]) != data[-1]:
        return FAULT, 0, [1], {"result": "fault", "tag": None, "value": 1}
    kind, n, tag = data[0] & 7, data[0] >> 3 & 7, data[0] >> 6
    p = data[1:-1]

    def refuse(reason):
        return REFUSED, tag, [reason], {"result": "refused", "tag": tag, "value": reason}

    def good(reply, result, value):
        return (None if kind == SHOUT else kind), tag, reply, {"result": result, "tag": tag, "value": value}

    if kind not in LENGTHS:
        return refuse(1)
    if not LENGTHS[kind][0] <= n <= LENGTHS[kind][1]:
        return refuse(2)
    if kind == ASK:
        return good([txn["stock"] & 255, txn["stock"] >> 8, txn["grade"]], "status", None)
    if kind == DRAW:
        amount = p[0] | p[1] << 8
        if amount == 0:
            return refuse(3)
        if amount > txn["stock"]:
            return refuse(4)
        left = txn["stock"] - amount
        return good([left & 255, left >> 8], "grant", amount)
    if kind == PEEK:
        first, count = p
        if count == 0 or count > 7 or first + count > 8:
            return refuse(3)
        return good(list(txn["page"][first:first + count]), "data", [first, count])
    if kind == LABEL:
        return good([sum(p) % 256], "label", list(p))
    return good([], "shout", p[0])


def transact(d, txn, k):
    # The sheet allows 150,000 ticks here, but 12 exchanges must fit into 1,000,000: see reader_notes.md.
    yield from at_wire(d, d.t + d.span(1, 600, 40000))
    d.drive("RDY", 1)
    data, fault, end = yield from receive(d)
    if fault is not None:
        yield from send(d, end + d.span(380, 420, 460), FAULT, 0, [fault])
        return {"result": "fault", "tag": None, "value": fault}
    kind, tag, payload, answer = decide(txn, data)
    if kind is not None:
        yield from send(d, end + d.span(70, 105, 140), kind, tag, payload)
    return answer
