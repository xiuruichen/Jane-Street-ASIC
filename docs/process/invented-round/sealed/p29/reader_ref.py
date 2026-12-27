"""Carousel Link: a dosing head (the device), built from sheet.md alone.

Bench timing: the device sees an edge LAG ticks after it happened, and a level it sets at tick T is on the wire at T + 1.
All times below are therefore converted to ticks on the wire.
"""
LAG = 3             # an edge seen at tick t happened at t - LAG
OUT = 1             # a drive() at tick t is visible at t + OUT

S, M, L = 0, 1, 2   # the circle S -> M -> L -> S
SPANS = ((50, 60, 70), (90, 100, 110), (130, 140, 150))
BROKEN = 200        # a level that lasts longer than this breaks the message off


def setup(d):
    d.drive("READY", 0)     # LINE is not driven from the start


def width(ticks):
    return S if ticks < 80 else M if ticks < 120 else L


def check(start, body):
    s = start + sum((37 + 22 * i) * b for i, b in enumerate(body))
    return 65535 - s % 65536


def at(d, tick):
    """Wait so that a drive() or release() done next takes effect on the wire at this tick (or as soon as possible)."""
    yield from d.until(tick - OUT)


def ready_low(d, first_fall):
    yield from at(d, first_fall + d.span(0, 40, 400))
    d.drive("READY", 0)


def receive(d):
    """Returns (bytes or None if malformed, wire tick of the last edge), or None if the message was broken off."""
    yield from d.edge("LINE", "fall")
    last = d.t
    d.spawn(ready_low(d, last - LAG))
    widths, bits = [], []
    while True:
        if (yield from d.change("LINE", BROKEN + 1)) is None:
            return None
        now = width(d.t - last)
        last = d.t
        if len(widths) >= 2:                    # the opening mark is over
            step = (now - widths[-1]) % 3
            if step == 0:                       # repeated width: closing mark
                break
            bits.append(step - 1)
        widths.append(now)
    good = widths[:2] == [L, L] and len(bits) % 8 == 0 and len(bits) >= 32
    if not good:                                # the sheet promises that this never happens
        return None, last - LAG
    data = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    return data, last - LAG


def send(d, first_fall, message):
    """Send a message whose first falling edge is on the wire at first_fall, then let go of LINE."""
    widths = [L, L]
    for byte in message:
        for i in range(7, -1, -1):
            widths.append((widths[-1] + 1 + (byte >> i & 1)) % 3)
    widths.append(widths[-1])

    tick, level = first_fall, 0
    yield from at(d, tick)
    d.drive("LINE", level)
    for w in widths:
        tick += d.span(*SPANS[w])
        level ^= 1
        yield from at(d, tick)
        d.drive("LINE", level)
    yield from at(d, tick + d.span(20, 40, 60))
    d.release("LINE")
    yield from d.sleep(OUT)                     # the release has reached the wire


def decide(kind, data, gauges, valves, limit):
    """Returns (answer code, value or None)."""
    if kind not in (1, 2):
        return 1, None
    if len(data) != (1 if kind == 1 else 3):
        return 4, None
    if data[0] > 3 if kind == 1 else data[0] >= valves:
        return 2, None
    if kind == 1:
        return 0, gauges[data[0]]
    amount = data[1] | data[2] << 8
    if amount > limit:
        return 3, None
    return 0, limit - amount


def result(status, kind=None, tag=None, data=(), answer=None):
    return {"status": status, "kind": kind, "tag": tag, "data": list(data), "answer": answer}


def transact(d, txn, k):
    own, gauges = txn["head"], list(txn["gauges"])
    valves, limit = txn["valves"], txn["limit"]

    yield from d.wait("LINE", 1)
    d.drive("READY", 1)
    got = yield from receive(d)

    if got is None:
        out = result("broken")
    else:
        message, last_edge = got
        if message is None or check(11000, message[:-2]) != message[-2] | message[-1] << 8:
            out = result("damaged")
        else:
            head, kind = message[0] >> 4, message[0] & 15
            tag, data = message[1], message[2:-2]
            if head == 15:
                out = result("noted", kind, tag, data)
            elif head != own:
                out = result("other", kind, tag, data)
            elif kind == 3:
                out = result("noted", kind, tag, data)
            else:
                answer, value = decide(kind, data, gauges, valves, limit)
                reply = [own << 4 | answer, tag]
                if answer == 0:
                    reply += [value & 255, value >> 8]
                c = check(message[-2] | message[-1] << 8, reply)
                reply += [c & 255, c >> 8]
                # LINE rests at 1 by itself, so the device starts to drive only with the first falling edge
                yield from send(d, last_edge + d.span(120, 300, 480), reply)
                out = result("answered", kind, tag, data, answer)

    yield from d.wait("LINE", 1)                # after a break in a low interval: wait for the rise to rest
    yield from d.wait("READY", 0)               # never leave with the falling edge of READY still pending
    return out
