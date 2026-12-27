"""Tricklet dosing controller (the device), built from sheet.md alone.

Times named "edge" are true wire times. A level driven at d.t is on the wire at d.t + 1, and the device sees every
edge LAG ticks late; at() and seen() correct for this.
"""

FAULTS = {}

WIRES = ("A", "B", "C")
LAG = 3                                 # the bench shows each wire 3 ticks late
ASK, OFFER, BUSY, TAKE, LEAVE, AGAIN = 0x6, 0x5, 0x9, 0xC, 0x3, 0xA
PEER_STEPS = 32                         # every peer message: 2 head + 28 data + 2 tail
STEP_TIMEOUT = 200                      # only a safety net, the peer never stops inside a message


def at(d, tick):
    """Wait so that a drive or release made now takes effect on the wire at ``tick``."""
    yield from d.until(tick - 1)


def seen(d):
    """True time of an edge that the device has noticed just now."""
    return d.t - LAG


def check_field(data):
    r = 0x7E19
    for byte in data:
        r ^= byte
        for _ in range(8):
            r = (r >> 1) ^ 0xB2D5 if r & 1 else r >> 1
    return r


def low_high(n):
    return [n & 0xFF, n >> 8]


def states_of(data):
    """All states of a device message, head and tail included."""
    out = [5, 2]
    i = 0
    for byte in data:
        for shift in (0, 2, 4, 6):
            out.append((out[-1] + (4 if i % 2 else 1) + (byte >> shift & 3)) % 8)
            i += 1
    out.append(5 if out[-1] == 7 else 7)
    out.append(0)
    return out


def send(d, kind, tag, body, start, first):
    """Send a message: wires driven (at 0) from ``start``, first edge at ``first``. Returns the tick of its last edge."""
    data = [16 * kind + tag] + body
    data += low_high(check_field(data))
    yield from at(d, start)
    for n in WIRES:
        d.drive(n, 0)
    state, step, last = 0, first, first
    for new in states_of(data):
        moving = [b for b in range(3) if (state ^ new) >> b & 1]
        leader = moving[d.span(0, 0, len(moving) - 1)]          # one wire makes the first edge
        moves = sorted((0 if b == leader else d.span(0, 0, 4), b) for b in moving)
        for offset, b in moves:
            yield from at(d, step + offset)
            d.drive(WIRES[b], new >> b & 1)
        last = step + moves[-1][0]
        state = new
        step += d.span(50, 60, 70)                              # T2
    yield from at(d, last + d.span(10, 24, 40))                 # T3d
    for n in WIRES:
        d.release(n)
    return last


def receive(d, deadline):
    """Returns None if no edge comes before d.t reaches ``deadline``, else (bytes or None if damaged, last edge)."""
    states, last = [], None
    while len(states) < PEER_STEPS:
        left = deadline - d.t if not states else STEP_TIMEOUT
        if left <= 0 or (yield from d.change(WIRES, left)) is None:
            if not states:
                return None
            break
        last = seen(d)
        valid = d.t + 8                                         # the state is valid 8 ticks after the first edge
        while d.t < valid:
            if (yield from d.change(WIRES, valid - d.t)) is not None:
                last = seen(d)
        states.append(sum(d.level(n) << b for b, n in enumerate(WIRES)))
    return decode(states), last


def decode(states):
    if len(states) != PEER_STEPS or states[:2] != [2, 5]:
        return None
    if states[-2:] != [5 if states[-3] == 7 else 7, 0]:
        return None
    pairs, old = [], 5
    for i, new in enumerate(states[2:-2]):
        v = (new - old - (4 if i % 2 else 1)) % 8
        if v > 3:
            return None                                         # illegal advance
        pairs.append(v)
        old = new
    data = [sum(pairs[i + j] << 2 * j for j in range(4)) for i in range(0, len(pairs), 4)]
    return data if data[-2:] == low_high(check_field(data[:-2])) else None


def reply(d, kind, tag, body, edge):
    """Send TAKE, LEAVE or AGAIN after an answer whose last edge was at ``edge``."""
    gap = d.span(40, 95, 150)                                   # T5
    start = d.span(40, gap, gap)                                # driving at 0 may begin 40 ticks after the answer
    return (yield from send(d, kind, tag, body, edge + start, edge + gap))


def lower(d, tick):
    yield from at(d, tick)
    d.drive("L", 0)
    d.mem["fall"] = d.t + 1
    yield from d.wait("L", 0)                                   # returns once the fall has been seen...
    yield from d.until(d.mem["fall"] + LAG)                     # ...and in any case after it has happened


def answer(result, tries, amount=None, code=None, stock=None):
    return {"result": result, "amount": amount, "code": code, "stock": stock, "tries": tries}


def setup(d):
    d.drive("L", 0)


def transact(d, txn, k):
    tag, want, least = txn["tag"], txn["want"], txn["least"]
    if "fall" in d.mem:
        yield from at(d, d.mem["fall"] + 400)                   # T8, only a minimum
    d.drive("L", 1)
    rise = d.t + 1
    gap = d.span(60, 120, 200)                                  # T1
    start = d.span(0, gap, gap)                                 # driving at 0 may begin with the rise of L
    edge = yield from send(d, ASK, tag, [txn["well"]] + low_high(want), rise + start, rise + gap)

    tries = 1
    while True:
        give_up = edge + d.span(800, 900, 1000)                 # T7
        got = yield from receive(d, give_up - 1)
        if got is None:
            yield from lower(d, give_up)
            return answer("silent", tries)
        data, edge = got
        if data is not None or tries == 2:
            break
        edge = yield from reply(d, AGAIN, tag, [], edge)
        tries = 2

    if data is None:
        out = answer("damaged", tries)
    elif data[0] & 15 != tag or data[0] >> 4 not in (OFFER, BUSY):
        out = answer("stray", tries)
    else:
        amount, code, stock = data[1] | data[2] << 8, data[3], data[4]
        if data[0] >> 4 == BUSY:
            out = answer("busy", tries, amount, code, stock)
        elif amount >= least:
            amount = min(want, amount)
            edge = yield from reply(d, TAKE, tag, low_high(amount), edge)
            out = answer("taken", tries, amount, code, stock)
        else:
            edge = yield from reply(d, LEAVE, tag, low_high(least - amount), edge)
            out = answer("declined", tries, amount, code, stock)
    yield from lower(d, edge + d.span(40, 95, 150))             # T6
    return out
