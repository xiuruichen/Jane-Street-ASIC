"""SPINDLE cartridge (the device), built from sheet.md alone."""

SEEN_LATE = 3       # the bench shows every edge to the device 3 ticks late ...
DRIVE_LATE = 1      # ... and a level the device drives is on the wire one tick later

# Lengths as positions on the ring S -> M -> L -> S
S, M, L = 0, 1, 2
SPANS = {S: (52, 60, 68), M: (92, 100, 108), L: (132, 140, 148)}
OPENING = (292, 300, 308)
CLOSING = (192, 200, 208)
T2 = (0, 200, 400)
T3 = (120, 300, 480)

WHO, TAKE, PEEK, TELL = range(4)


def setup(d):
    d.drive("RDY", 0)
    d.release("LINE")


def rotl(v, n):
    return ((v << n) | (v >> (8 - n))) & 0xFF


def check(data, p, q):
    for b in data:
        p = rotl((p + b) & 0xFF, 3)
        q = rotl(q ^ p, 1)
    return p, q


def drop_ready(d, first_fall):
    """RDY falls T2 after the first falling edge of the call; runs beside the reception."""
    yield from d.until(first_fall + d.span(*T2) - DRIVE_LATE)
    d.drive("RDY", 0)


def receive(d):
    """Receive one call. Returns (bytes, true tick of its last rising edge)."""
    last = yield from d.edge("LINE", "fall")
    d.spawn(drop_ready(d, last - SEEN_LATE))
    last = yield from d.edge("LINE", "rise")        # end of the opening mark
    last = yield from d.edge("LINE", "fall")        # end of the reference interval
    prev, bits = M, []
    while True:
        now = yield from d.edge("LINE")
        length, last = now - last, now
        if length > 170:                            # closing mark
            break
        cur = S if length < 80 else M if length < 120 else L
        bits.append(0 if (cur - prev) % 3 == 1 else 1)
        prev = cur
    data = [sum(bit << i for i, bit in enumerate(bits[n:n + 8])) for n in range(0, len(bits), 8)]
    return data, last - SEEN_LATE


def send(d, data, start):
    """Send a message whose first falling edge is on the wire at tick ``start``."""
    lengths = [OPENING, SPANS[M]]
    cur = M
    for b in data:
        for i in range(8):
            cur = (cur + (2 if b >> i & 1 else 1)) % 3
            lengths.append(SPANS[cur])
    lengths.append(CLOSING)

    at, low = start - DRIVE_LATE, True
    for limits in lengths:
        yield from d.until(at)
        if low:
            d.drive("LINE", 0)
        else:
            d.release("LINE")
        low = not low
        at += d.span(*limits)
    yield from d.until(at)
    d.release("LINE")
    yield from d.wait("LINE", 1)                    # the last rising edge has really happened


def transact(d, txn, k):
    d.drive("RDY", 1)
    call, end = yield from receive(d)
    head, body, (p, q) = call[0], call[1:-2], call[-2:]
    tag, kind = head >> 2, head & 3

    if kind == TELL:
        return {"kind": "tell", "tag": tag, "text": body}

    if kind == WHO:
        answer = [txn["lot"] >> 8, txn["lot"] & 0xFF, txn["model"]]
        result = {"kind": "who", "tag": tag}
    elif kind == TAKE:
        asked = body[0] << 8 | body[1]
        granted = min(asked, max(0, txn["stock"] - txn["reserve"]))
        left = txn["stock"] - granted
        answer = [granted >> 8, granted & 0xFF, left >> 8, left & 0xFF]
        result = {"kind": "take", "tag": tag, "asked": asked, "granted": granted}
    else:
        count, first = body[0] >> 4, body[0] & 0x0F
        answer = [txn["label"][(first + i) % 8] for i in range(count)]
        result = {"kind": "peek", "tag": tag, "first": first, "count": count}

    reply = [head ^ 0xFF] + answer
    reply += check(reply, p, q)                     # goes on from the check of the call
    yield from send(d, reply, end + d.span(*T3))
    return result
