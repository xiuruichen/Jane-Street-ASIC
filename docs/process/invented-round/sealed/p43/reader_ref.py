"""DOSELANE dosing head, built from sheet.md alone. Numbers such as "N3" refer to reader_notes.md."""

# The device sees a wire 3 ticks late, and what it drives is on the wire 1 tick after the call.
SEEN = 3
OUT = 1

GAP = 400           # no CK rise for this long after a CK fall: broken off (longest legal gap 200, earliest ERR 600)


def at(d, seen_edge, delay):
    """Wait so that a drive made now is on the wire `delay` ticks after the edge that was seen at `seen_edge`.

    Delays below SEEN + OUT = 4 cannot be reached; then it returns at once (N1).
    """
    yield from d.until(seen_edge - SEEN + delay - OUT)


def checksum(data, p, q):
    for i, b in enumerate(data, 1):
        p = (p + b) & 0xFF
        p = ((p << 3) | (p >> 5)) & 0xFF
        q = ((q ^ p) + i) & 0xFF
    return p, q


def lanes(d, state):
    d.drive("L0", state & 1)
    d.drive("L1", state >> 1)


def ready_falls(d, first_rise):
    yield from at(d, first_rise, d.span(0, 100, 400))                   # T1
    d.drive("RDY", 0)


def receive(d):
    """Returns (whole bytes, complete?, tick at which the last CK fall was seen)."""
    data, old, value, count, fall = [], 3, 0, 0, None
    while True:
        rise = yield from d.edge("CK", "rise", None if fall is None else GAP)
        if rise is None:
            return data, False, fall
        if fall is None:
            d.spawn(ready_falls(d, rise))
        new = 2 * d.level("L1") + d.level("L0")
        value = value << 2 | (new - old - 1) % 4
        old = new
        count += 1
        if count == 4:
            data.append(value)
            value = count = 0
        fall = yield from d.edge("CK", "fall")
        if len(data) >= 2 and len(data) == (data[1] & 15) + 4:
            return data, True, fall


def error_pulse(d, fall, delay):
    yield from at(d, fall, delay)                                       # T5 or T6
    d.drive("ERR", 1)
    yield from d.sleep(d.span(180, 240, 300))                           # T7
    d.drive("ERR", 0)
    yield from d.sleep(OUT)                                             # until it is on the wire


def reply(d, fall, frame):
    yield from at(d, fall, d.span(120, 300, 480))                       # T2: claim
    state = 0
    lanes(d, state)
    for b in frame:
        for shift in (6, 4, 2, 0):
            state = (state + (b >> shift & 3) + 1) % 4
            rise = yield from d.edge("CK", "rise")
            yield from at(d, rise, d.span(0, 16, 40))                   # T3
            lanes(d, state)
    fall = yield from d.edge("CK", "fall")
    yield from at(d, fall, d.span(20, 60, 120))                         # T4
    d.release("L0")
    d.release("L1")
    yield from d.sleep(OUT)


def decide(txn, kind, load):
    """Rows 5 to 10 of section 7: (reply kind, reply load, event, data)."""
    if kind == 1:
        valve, amount = load[0], load[1] | load[2] << 8
        if not txn["open"] >> valve & 1:
            return 14, [1], "refused", [1]
        if amount > txn["stock"]:
            return 14, [2], "refused", [2]
        left = txn["stock"] - amount
        return 8, [left & 255, left >> 8], "dose", [valve, amount, left]
    if kind == 2:
        index = load[0]
        value = txn["gauges"][index]
        return 9, [index, value & 255, value >> 8], "gauge", [index]
    if kind == 6:
        return 10, [], "label", list(load)
    return 14, [3], "refused", [3]


def setup(d):
    d.drive("RDY", 0)
    d.drive("ERR", 0)
    d.release("L0")
    d.release("L1")


def transact(d, txn, k):
    d.drive("RDY", 1)
    data, complete, fall = yield from receive(d)

    if not complete:
        yield from error_pulse(d, fall, d.span(600, 750, 900))          # T6
        return {"event": "cut", "tag": None, "data": [len(data)]}

    body, sent = data[:-2], tuple(data[-2:])
    if checksum(body, 0xC3, 0x5A) != sent:
        yield from error_pulse(d, fall, d.span(120, 300, 480))          # T5
        return {"event": "garbled", "tag": None, "data": []}

    unit, kind, tag, load = body[0] >> 4, body[0] & 15, body[1] >> 4, body[2:]
    if unit == 15:
        return {"event": "notice", "tag": tag, "data": load}
    if unit != txn["unit"]:
        return {"event": "foreign", "tag": None, "data": []}

    r_kind, r_load, event, result = decide(txn, kind, load)
    frame = [unit << 4 | r_kind, tag << 4 | len(r_load)] + r_load
    frame += checksum(frame, *sent)
    yield from reply(d, fall, frame)
    return {"event": event, "tag": tag, "data": result}
