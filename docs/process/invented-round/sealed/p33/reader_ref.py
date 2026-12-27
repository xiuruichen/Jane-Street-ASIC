"""TURNSTILE pod, built from sheet.md alone. Interface: see softbench.py.

Timing: the device sees an edge 3 ticks late, and what it drives is on the wire one tick later. An edge that is seen
at tick s happened at s - 3. To put an edge on the wire n ticks after it, the device must drive at s + n - 4 (REACT).
Times below REACT cannot be reached; the device then acts at once.
"""
REACT = 4

RING = {(0, 1): 0, (1, 0): 1, (0, 0): 2}        # (DA, DB) -> place in the ring A, B, C
LEVELS = {place: pair for pair, place in RING.items()}
OPEN = (1, 1)
C = 2

GAUGE, DOSE, HOLD, FREE = 0x3, 0x5, 0xA, 0xC
LENGTH = {GAUGE: 20, DOSE: 44, HOLD: 28, FREE: 20}      # bits without the stop step
LEVEL, GRANT, DENY = 0x6, 0x9, 0xE
EVERYONE = 15


# ---- bits and check value ----
def crc(bits, r):
    for b in bits:
        x = (r >> 11) ^ b
        r = (r << 1) & 0xFFF
        if x:
            r ^= 0x4B7
    return r


def lsb_first(value, n):
    return [(value >> i) & 1 for i in range(n)]


def msb_first(value, n):
    return [(value >> i) & 1 for i in reversed(range(n))]


def number(bits):
    """Value of a field that was sent least significant bit first."""
    return sum(b << i for i, b in enumerate(bits))


# ---- wires ----
def show(d, pair):
    for name, level in zip(("DA", "DB"), pair):
        if level:
            d.release(name)
        else:
            d.drive(name, 0)


def drop_ready(d, seen):
    yield from d.until(seen + d.span(0, 100, 400) - REACT)      # T1
    d.drive("RDY", 0)


def receive(d):
    """Takes the steps of a request. Returns (bits or None if a symbol was repeated, tick at which STEP was seen to
    fall in the stop step). TOOK is still high then."""
    bits, last, good = [], C, True
    while True:
        yield from d.wait("STEP", 1)
        seen = d.t
        pair = (d.level("DA"), d.level("DB"))
        yield from d.until(seen + d.span(0, 40, 120) - REACT)   # T4
        d.drive("TOOK", 1)
        yield from d.wait("STEP", 0)
        seen = d.t
        if pair == OPEN:
            return (bits if good else None), seen
        place = RING[pair]
        turn = (place - last) % 3
        if turn == 0:
            good = False
        else:
            bits.append(1 if turn == 1 else 0)
        last = place
        yield from d.until(seen + d.span(0, 40, 120) - REACT)   # T6
        d.drive("TOOK", 0)


def reply_step(d, pair):
    yield from d.wait("STEP", 1)
    seen = d.t
    # T4 together with T7: the symbol changes REACT ticks after STEP at the earliest and must then be steady for 12.
    t4 = d.span(REACT + 12, 40, 120)
    t7 = d.span(12, min(24, t4 - REACT), t4 - REACT)
    yield from d.until(seen + t4 - t7 - REACT)
    show(d, pair)
    yield from d.until(seen + t4 - REACT)
    d.drive("TOOK", 1)
    yield from d.wait("STEP", 0)
    seen = d.t
    yield from d.until(seen + d.span(0, 40, 120) - REACT)       # T6
    d.drive("TOOK", 0)


# ---- section 8 ----
def decide(d, txn, bits):
    """Returns (what the user gets, bits of the reply before its check value, or None for silence)."""
    if bits is None or len(bits) < 20:
        return {"event": "damaged"}, None
    pod, verb = number(bits[0:4]), number(bits[4:8])
    if LENGTH.get(verb) != len(bits) or msb_first(crc(bits[:-12], 0x9D2), 12) != bits[-12:]:
        return {"event": "damaged"}, None
    if pod not in (txn["pod"], EVERYONE):
        return {"event": "foreign"}, None
    if verb == HOLD:
        d.mem["held"] = True
        return {"event": "hold", "reason": number(bits[8:16])}, None
    if verb == FREE:
        d.mem["held"] = False
        return {"event": "free"}, None
    if verb == GAUGE:
        body = lsb_first(txn["stock"], 16) + lsb_first(txn["temp"] & 0xFF, 8)
        return {"event": "gauge"}, lsb_first(LEVEL, 4) + body
    volume, speed = number(bits[8:24]), number(bits[24:32])
    if d.mem.get("held"):
        cause = 1
    elif speed > txn["top_speed"]:
        cause = 2
    elif volume > txn["stock"]:
        cause = 3
    else:
        return ({"event": "grant", "volume": volume, "speed": speed},
                lsb_first(GRANT, 4) + lsb_first(txn["stock"] - volume, 16))
    return ({"event": "deny", "cause": cause, "volume": volume, "speed": speed},
            lsb_first(DENY, 4) + lsb_first(cause, 4))


# ---- interface ----
def setup(d):
    d.drive("TOOK", 0)
    d.drive("RDY", 0)
    d.release("DA")
    d.release("DB")
    d.mem["held"] = False


def transact(d, txn, k):
    d.drive("RDY", 1)
    while (d.level("DA"), d.level("DB")) != LEVELS[C]:          # the host opens the request
        yield from d.change(("DA", "DB"))
    d.spawn(drop_ready(d, d.t))                                 # T1 may last longer than the first steps

    bits, seen = yield from receive(d)
    result, reply = decide(d, txn, bits)

    took_at = seen + d.span(0, 40, 120) - REACT                 # T6
    if reply is None:
        yield from d.until(took_at)
        d.drive("TOOK", 0)
    else:
        open_at = seen + d.span(30, 80, 140) - REACT            # T8, independent of T6
        for tick, action in sorted([(took_at, "took"), (open_at, "open")]):
            yield from d.until(tick)
            if action == "took":
                d.drive("TOOK", 0)
            else:
                show(d, LEVELS[C])
        # The check value of a good request is its last 12 bits; it starts the register of the reply.
        start = crc(bits[:-12], 0x9D2)
        place = C
        for b in reply + msb_first(crc(reply, start), 12):
            place = (place + (1 if b else -1)) % 3
            yield from reply_step(d, LEVELS[place])
        yield from reply_step(d, OPEN)

    yield from d.wait("TOOK", 0)                                # the last fall is really on the wire
    yield from d.wait("RDY", 0)                                 # after a very short request T1 may still be running
    return result
