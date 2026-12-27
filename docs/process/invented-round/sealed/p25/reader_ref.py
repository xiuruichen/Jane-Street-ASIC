"""DRIPLINE dosing cartridge, built from sheet.md alone.

All times below are ticks at which an edge is visible on the wires. Two offsets of the bench are compensated:
  - a level set with d.drive() at tick t is on the wire at t + 1 (see at()),
  - the device sees a wire LAG ticks late, so an edge reported at t was on the wire at t - LAG.
"""

LAG = 3

KINDS = {0x3: ("SENSE", 6), 0x6: ("DOSE", 8), 0xC: ("MARK", 9)}     # name, nibbles in all
SILENT = {"to": None, "kind": None, "tag": None, "value": None}


def setup(d):
    d.drive("BEAT", 0)
    d.drive("RDY", 0)
    d.release("LANE")


def at(d, tick):
    """Wait so that a drive() or release() done now is on the wire at ``tick``."""
    yield from d.until(tick - 1)


# ---- coding and check ----
def check(w, nibbles):
    for n in nibbles:
        s = (w + n) & 0xFF
        w = (((s << 3) | (s >> 5)) & 0xFF) ^ 0x2D
    return w


def encode(nibbles):
    bits = []
    for n in nibbles:
        bits += [(n >> 3) & 1, (n >> 2) & 1, (n >> 1) & 1, n & 1, 1 - (n & 1)]
    return bits


def decode(bits):
    """Returns the nibbles of an undamaged request, or None."""
    if len(bits) % 5:
        return None
    nibbles = []
    for i in range(0, len(bits), 5):
        a, b, c, e, hinge = bits[i:i + 5]
        if hinge == e:
            return None
        nibbles.append(a << 3 | b << 2 | c << 1 | e)
    if len(nibbles) < 2 or nibbles[1] not in KINDS or len(nibbles) != KINDS[nibbles[1]][1]:
        return None
    if check(0xB4, nibbles[:-2]) != (nibbles[-2] << 4 | nibbles[-1]):
        return None
    return nibbles


def number(nibbles):
    v = 0
    for n in nibbles:
        v = v << 4 | n
    return v


def three(v):
    return [(v >> 8) & 15, (v >> 4) & 15, v & 15]


def decide(txn, bits):
    """Returns (result for the user, reply nibbles or None for silence)."""
    msg = decode(bits)
    if msg is None:
        return dict(SILENT, result="damaged"), None
    unit, code, tag = msg[:3]
    if unit != txn["unit"] and unit != 15:
        return dict(SILENT, result="foreign"), None

    kind, arg = KINDS[code][0], number(msg[3:-2])
    reason, value, body = None, arg, []
    if kind == "SENSE":
        if arg <= 2:
            value = txn[("stock", "heat", "limit")[arg]]
            body = three(value)
        else:
            reason = 1
    elif kind == "DOSE":
        if arg > txn["limit"]:
            reason = 2
        elif arg > txn["stock"]:
            reason = 3
        else:
            body = three(txn["stock"] - arg)

    if reason is None:
        result, reply = "done", [0xA, tag] + body
    else:
        result, reply, value = "refused", [0x5, tag, reason], reason
    user = {"result": result, "to": "all" if unit == 15 else "me", "kind": kind, "tag": tag, "value": value}
    if unit == 15:
        return user, None
    w = check(msg[-2] << 4 | msg[-1], reply)
    return user, reply + [w >> 4, w & 15]


# ---- wires ----
def lower_ready(d, tick):
    yield from at(d, tick)
    d.drive("RDY", 0)


def receive(d, rise):
    """Beats for the request. Returns its bits and the tick of the last falling edge."""
    bits = []
    while True:
        yield from at(d, rise)
        d.drive("BEAT", 1)
        fall = rise + d.span(36, 42, 48)                    # T4
        yield from at(d, fall)
        d.drive("BEAT", 0)
        yield from d.until(fall + LAG)                      # what is seen now was on the wires at the falling edge
        bits.append(d.level("LANE"))
        if d.level("CALL") == 0:
            return bits, fall
        rise = fall + d.span(36, 42, 48)                    # T5


def send(d, bits, last):
    """Sends the reply; ``last`` is the tick of the last falling edge of the request."""
    plan = []                                               # (tick, wire, level or None to let go)
    fall = last
    for i, bit in enumerate(bits):
        low = d.span(36, 42, 48) if i else d.span(80, 110, 140)     # T5, or T8 for the first cell
        high = d.span(36, 42, 48)                           # T4
        latest = low + high - 16                            # T10: the bit is there 16 ticks before the fall
        if i:
            put = d.span(10, min(42, latest), latest)       # T11
        else:
            put = d.span(60, min(110, latest), latest)      # T9
        plan.append((fall + put, "LANE", bit))
        plan.append((fall + low, "BEAT", 1))
        fall += low + high
        plan.append((fall, "BEAT", 0))
    end = fall + d.span(10, 30, 60)                         # T12
    plan.append((end, "LANE", None))
    plan.sort(key=lambda p: p[0])
    for tick, wire, level in plan:
        yield from at(d, tick)
        if level is None:
            d.release(wire)
        else:
            d.drive(wire, level)
    return end


def transact(d, txn, k):
    d.drive("RDY", 1)
    called = (yield from d.edge("CALL", "rise")) - LAG
    # T2 and T3 are independent: RDY may fall after the first beats. Ticks before "now" are done at once.
    ready_low = called + d.span(0, 60, 400)                 # T2
    d.spawn(lower_ready(d, ready_low))
    bits, last = yield from receive(d, called + d.span(40, 120, 400))   # T3

    user, reply = decide(txn, bits)
    if reply is None:
        end = last + 100
    else:
        end = yield from send(d, encode(reply), last)
    # A very short request can be over before a late T2; RDY must have fallen before the next exchange raises it.
    yield from d.until(max(end, ready_low) + 2)
    return user
