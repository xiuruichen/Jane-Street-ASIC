"""RONDEL listener, built from sheet.md alone. Interface: softbench.py."""

LAG = 3                 # the device sees every edge 3 ticks late
CUT = 500               # more than this without an edge: the rotor has stopped
POLY, START = 0x755B, 0xC3A5
A, B, C, BAR = 0, 1, 2, 3


def setup(d):
    d.drive("RDY", 0)


def letter(ticks):
    """Nearest interval of section 3; the limits lie midway between the allowed ranges."""
    if ticks < 88:
        return A
    if ticks < 136:
        return B
    if ticks < 227:
        return C
    return BAR


def crc(bits):
    r = START
    for b in bits:
        f = (r >> 15) ^ b
        r = (r << 1) & 0xFFFF
        if f:
            r ^= POLY
    return r


def low_first(bits):
    return sum(b << i for i, b in enumerate(bits))


def high_first(bits):
    v = 0
    for b in bits:
        v = v << 1 | b
    return v


def word(lo, hi, signed):
    v = lo | hi << 8
    return v - 0x10000 if signed and v & 0x8000 else v


def result(status, restarts, nbytes, kind=None, seq=None, values=None):
    return {"status": status, "restarts": restarts, "bytes": nbytes,
            "kind": kind, "seq": seq, "values": values}


def judge_message(bits, restarts, rotor):
    """Result of a complete message: the first status of section 6 that applies."""
    data = [low_first(bits[i:i + 8]) for i in range(0, len(bits) - 16, 8)]
    total = len(bits) // 8
    if crc(bits[:-16]) != high_first(bits[-16:]):
        return result("check", restarts, total)
    if data[0] & 31 != rotor:
        return result("foreign", restarts, total)
    kind, n, seq, body = data[0] >> 5, data[1] & 15, data[1] >> 4, data[2:]
    if kind == 1 and n == 2:
        name, values = "BEAT", [word(body[0], body[1], False)]
    elif kind == 2 and n in (2, 4, 6, 8, 10, 12):
        name, values = "STRAIN", [word(body[i], body[i + 1], True) for i in range(0, n, 2)]
    elif kind == 3 and n == 3:
        name, values = "HEAT", [body[0], word(body[1], body[2], True)]
    elif kind == 4 and n == 0:
        name, values = "LAST", []
    else:
        return result("strange", restarts, total, None, seq, body)
    return result("ok", restarts, total, name, seq, values)


def drop_ready(d, tick):
    """RDY falls on the wire at this tick, beside the reception (it may be later than the end of the bar)."""
    yield from d.until(tick - 1)        # a drive is visible one tick later
    d.drive("RDY", 0)


def receive(d, rotor, last):
    """Follows the edges from the first rising edge (at tick last) to the deciding event.
    Returns the result and the tick of the last edge seen."""
    bits, restarts, before, need = [], 0, None, None    # before: letter before; None: first bar not over yet
    while True:
        if (yield from d.change("RIM", CUT + 1)) is None:
            return result("cut", restarts, len(bits) // 8), last
        now = d.t - LAG
        x, was_high = letter(now - last), d.level("RIM") == 0
        last = now
        if x == BAR and was_high:
            if before is not None:
                restarts += 1
            bits, before, need = [], B, None            # after a bar the interval before counts as B
            continue
        if before is None or x == BAR or x == before:   # the first two are impossible according to the sheet
            return result("slip", restarts, len(bits) // 8), last
        bits.append(0 if x == (before + 1) % 3 else 1)
        before = x
        if len(bits) == 16:
            need = 8 * (low_first(bits[8:12]) + 4)
        if len(bits) == need:
            return judge_message(bits, restarts, rotor), last


def settle(d, last):
    """Waits until RIM has been low without a break for the quiet time. All edges are ignored otherwise."""
    quiet = d.span(500, 600, 1000)      # the sheet has no maximum; 1000 is my choice
    while True:
        if d.level("RIM"):
            yield from d.edge("RIM", "fall")
            last = d.t - LAG
        left = last + quiet - d.t
        if left <= 0 or (yield from d.edge("RIM", "rise", left)) is None:
            return


def transact(d, txn, k):
    # The sheet allows 200,000 ticks, but 12 of those would break the limit for the run; 2000 is my choice.
    prepare = d.span(0, 200, 2000)
    if prepare > 1:
        yield from d.sleep(prepare - 1)
    d.drive("RDY", 1)
    yield from d.edge("RIM", "rise")
    first = d.t - LAG
    d.spawn(drop_ready(d, first + d.span(0, 100, 400)))
    reply, last = yield from receive(d, txn["rotor"], first)
    yield from settle(d, last)
    return reply
