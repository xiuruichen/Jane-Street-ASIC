"""A correct Tricklet device (dosing controller), with planted faults."""

FAULTS = {
    "check": "check field",             # wrong start value of the cyclic code
    "late": "within 150 ticks",         # reply after the deadline
    "fast": "sooner than 50 ticks",     # step time outside the tolerance
    "pairs": "wrong bytes",             # highest pair of each byte first
    "bytes": "wrong bytes",             # 16-bit numbers high byte first
    "skip": "never took place",         # the last exchange is left out
    "chatty": "must not be answered",   # replies to an answer with a foreign tag or kind
    "lenient": "wrong bytes",           # does not notice illegal steps
    "value": "transact returned",       # returns the offered amount instead of the taken one
    "kind_first": "transact returned",  # accepts BUSY without comparing the tag
    "hold": "still drives",            # lets go of the wires too late
    "patient": "still high",            # waits too long for a missing answer
}

ABC = ("A", "B", "C")
LAST = 9                             # number of the last exchange, for the fault "skip"
SEEN = 3                                # the device sees an edge this much later
OWN = 1                                 # what it drives is on the wire this much later


def crc(data, start=0x7E19):
    r = start
    for b in data:
        r ^= b
        for _ in range(8):
            r = (r >> 1) ^ 0xB2D5 if r & 1 else r >> 1
    return r


def number(d, x):
    return [x >> 8, x & 255] if d.fault == "bytes" else [x & 255, x >> 8]


def send(d, start, body):
    """Sends a message with its first step at tick start, lets go, and returns the tick of its last step."""
    c = crc(body, 0xFFFF if d.fault == "check" else 0x7E19)
    order = (6, 4, 2, 0) if d.fault == "pairs" else (0, 2, 4, 6)
    states = [5, 2]
    i = 0
    for b in body + [c & 255, c >> 8]:
        for s in order:
            states.append((states[-1] + (4 if i % 2 else 1) + (b >> s & 3)) % 8)
            i += 1
    states += [5 if states[-1] == 7 else 7, 0]
    t = last = start
    for s in states:
        yield from d.until(t)
        for b, n in enumerate(ABC):
            d.drive(n, s >> b & 1)
        last = t
        t += 40 if d.fault == "fast" else d.span(50, 60, 70)
    yield from d.until(last + (70 if d.fault == "hold" else d.span(10, 24, 40)))
    for n in ABC:
        d.release(n)
    return last


def receive(d, give_up):
    """Returns (body or None if damaged, tick of the last step as seen), or None if there was no answer by give_up."""
    states, t, timeout = [0], d.t, max(1, give_up - d.t)
    while len(states) < 33:
        if (yield from d.change(ABC, timeout)) is None:
            if len(states) == 1:
                return None
            return None, t
        t = d.t
        yield from d.until(t + 12)
        states.append(d.level("A") + 2 * d.level("B") + 4 * d.level("C"))
        timeout = 200
    good = states[1:3] == [2, 5] and states[31] == (5 if states[30] == 7 else 7) and states[32] == 0
    data = [0] * 7
    for i in range(28):
        v = (states[i + 3] - states[i + 2]) % 8 - (4 if i % 2 else 1)
        if not 0 <= v <= 3 and d.fault != "lenient":
            good = False
        data[i // 4] |= (v & 3) << 2 * (i % 4)
    if crc(data[:5]) != data[5] | data[6] << 8:
        good = False
    return (data[:5] if good else None), t


def result(name, tries, amount=None, code=None, stock=None):
    return {"result": name, "amount": amount, "code": code, "stock": stock, "tries": tries}


def setup(d):
    d.drive("L", 0)


def transact(d, txn, k):
    if d.fault == "skip" and k == LAST:
        yield from d.sleep(1000)
        return result("silent", 1)
    tag, want, least = txn["tag"], txn["want"], txn["least"]
    yield from d.until(d.mem.get("low", 0) + 420)
    d.drive("L", 1)
    end = yield from send(d, d.t + d.span(60, 120, 200), [0x60 | tag, txn["well"]] + number(d, want))
    tries = 1
    while True:
        give_up = end + (1300 if d.fault == "patient" else d.span(806, 900, 994))
        got = yield from receive(d, give_up)
        if got is None:
            fall, out = give_up, result("silent", tries)
            break
        body, seen = got
        zero = seen - SEEN - OWN        # driving at zero + x puts an edge x ticks after the last step of the answer
        reply_at = zero + (230 if d.fault == "late" else d.span(46, 95, 144))
        if body is None and tries == 1:
            end = yield from send(d, reply_at, [0xA0 | tag])
            tries = 2
            continue
        fall = zero + d.span(46, 95, 144)
        if body is None:
            out = result("damaged", tries)
            break
        kind, value = body[0] >> 4, body[1] | body[2] << 8
        foreign = body[0] & 15 != tag and not (d.fault == "kind_first" and kind == 0x9)
        if foreign or kind not in (0x5, 0x9):
            out = result("stray", tries)
            if d.fault == "chatty":
                end = yield from send(d, reply_at, [0x30 | tag, 0, 0])
                fall = end + 95
            break
        if kind == 0x9:
            out = result("busy", tries, value, body[3], body[4])
            break
        if value >= least:
            taken = min(value, want)
            out = result("taken", tries, value if d.fault == "value" else taken, body[3], body[4])
            message = [0xC0 | tag] + number(d, taken)
        else:
            out = result("declined", tries, value, body[3], body[4])
            message = [0x30 | tag] + number(d, least - value)
        end = yield from send(d, reply_at, message)
        fall = end + d.span(40, 95, 150)
        break
    yield from d.until(fall)
    d.drive("L", 0)
    d.mem["low"] = d.t
    yield from d.sleep(10)
    return out
