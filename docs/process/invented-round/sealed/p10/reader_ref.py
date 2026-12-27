"""HOPLINK controller (the device), built from sheet.md alone. Interface: see softbench.py.

All times kept here are ticks at which an edge is really on the wire:
  - a level driven at tick t is on the wire at t + 1
  - an edge seen at tick t was on the wire at t - LAG
"""

D = ("D2", "D1", "D0")          # most significant first
H = ("H2", "H1", "H0")
LAG = 3

ORDER, AGAIN, GO, DROP = 0x1D, 0x2E, 0x47, 0x78
OFFER, REFUSE, REPORT = 0x93, 0xA5, 0xC6
LENGTH = {OFFER: 4, REFUSE: 2, REPORT: 5}       # kind byte included, check byte not

SILENCE = 600                   # latest start of an answer after the last edge of the device's frame
SETTLE = 12                     # after the first edge of a symbol all its edges (skew <= 8) have been seen
QUIET = 92                      # no new symbol this long after the first edge of the last one: the frame is broken off


def check_byte(seed, data):
    return 250 - (seed + sum((2 * i + 3) * b for i, b in enumerate(data))) % 251


# ---- sending ----
def frame_states(data):
    """States of a whole frame, from the Head mark to Home. ``data`` includes the check byte."""
    states = [5]
    for b in data:
        for shift in (0, 2, 4, 6):
            states.append((states[-1] + 1 + (b >> shift & 3)) % 8)
    states.append((states[-1] + (7 if states[-1] == 2 else 6)) % 8)
    states.append(0)
    return states


def send(d, data, start):
    """Send a frame whose first edge is at tick ``start``. Returns the tick of its last edge."""
    old, first, last = 0, start, start
    for n, new in enumerate(frame_states(data)):
        if n:
            first += d.span(56, 64, 72)
        wires = [i for i in range(3) if (old ^ new) >> (2 - i) & 1]
        order = []
        while wires:                                    # any wire may be the early one
            order.append(wires.pop(d.span(0, 0, len(wires) - 1)))
        skew = d.span(0, 0, 8) if len(order) > 1 else 0
        offsets = [0] * len(order)
        offsets[-1] = skew
        if len(order) == 3:
            offsets[1] = d.span(0, skew // 2, skew)
        for i, offset in zip(order, offsets):
            yield from d.until(first + offset - 1)
            d.drive(D[i], new >> (2 - i) & 1)
        last = first + offsets[-1]
        old = new
    yield from d.until(last + 1)
    return last


# ---- receiving ----
def h_state(d):
    return 4 * d.level("H2") + 2 * d.level("H1") + d.level("H0")


def receive(d, asked):
    """Wait for the answer to the frame whose last edge was at tick ``asked``.

    Returns None after silence, else (bytes with check byte, or None if the frame is malformed; tick of the last edge).
    """
    if (yield from d.change(H, asked + SILENCE + LAG + 2 - d.t)) is None:
        return None
    state, pairs, good, head, tail = 0, [], True, True, False
    while True:
        first = last = d.t
        while d.t < first + SETTLE:
            if (yield from d.change(H, first + SETTLE - d.t)) is None:
                break
            last = d.t
        new = h_state(d)
        step = (new - state) % 8
        if head:
            good = step == 5
            head = False
        elif tail:
            if new == 0:                                # Home
                break
            good = tail = False
        elif 1 <= step <= 4:
            pairs.append(step - 1)
        elif step == (7 if state == 2 else 6):
            tail = True
        else:
            good = False
        state = new
        if (yield from d.change(H, first + QUIET - d.t)) is None:
            good = False
            break
    data = None
    if good and len(pairs) % 4 == 0:
        data = [sum(p << 2 * j for j, p in enumerate(pairs[i:i + 4])) for i in range(0, len(pairs), 4)]
    return data, last - LAG


def sound(data, seed, kinds):
    """The message without its check byte if the frame is sound, else None."""
    if not data or data[0] not in kinds or len(data) != LENGTH[data[0]] + 1:
        return None
    return data[:-1] if data[-1] == check_byte(seed, data[:-1]) else None


# ---- the exchange ----
def setup(d):
    for name in D:
        d.drive(name, 0)


def reaction(d, last):
    return last + d.span(20, 70, 120)


def transact(d, txn, k):
    def result(status, **more):
        out = {"status": status, "tries": tries, "ticket": None, "load": None,
               "reason": None, "delivered": None, "temp": None}
        out.update(more)
        return out

    tries = 1
    dose, limit = txn["dose"], txn["limit"]
    order = [ORDER, 16 * txn["grade"] + txn["chamber"], dose >> 8, dose & 255]
    order.append(check_byte(90, order))
    seed = order[-1]

    # The sheet lets the device start at any time; a short pause is enough.
    asked = yield from send(d, order, d.t + d.span(4, 40, 400))
    while True:
        answer = yield from receive(d, asked)
        msg = sound(answer[0], seed, (OFFER, REFUSE)) if answer else None
        if msg:
            break
        if tries == 2:
            return result("garbled" if answer else "silent")
        tries = 2
        if answer is None:
            asked = yield from send(d, order, asked + d.span(800, 900, 1000))
        else:
            again = [AGAIN]
            again.append(check_byte(order[-1], again))
            seed = again[-1]
            asked = yield from send(d, again, reaction(d, answer[1]))

    if msg[0] == REFUSE:
        return result("refused", reason=msg[1])

    ticket, load = msg[1], msg[2] << 8 | msg[3]
    offer_check = answer[0][-1]
    if load > limit:
        excess = load - limit
        frame = [DROP, ticket, excess >> 8, excess & 255]
    else:
        frame = [GO, ticket, (limit - load) // 256]
    frame.append(check_byte(offer_check, frame))
    asked = yield from send(d, frame, reaction(d, answer[1]))
    if load > limit:
        return result("dropped", ticket=ticket, load=load)

    answer = yield from receive(d, asked)
    msg = sound(answer[0], frame[-1], (REPORT,)) if answer else None
    if not msg or msg[1] != ticket:
        return result("unsure", ticket=ticket, load=load)
    temp = msg[4] - 256 if msg[4] > 127 else msg[4]
    return result("done", ticket=ticket, load=load, delivered=msg[2] << 8 | msg[3], temp=temp)
