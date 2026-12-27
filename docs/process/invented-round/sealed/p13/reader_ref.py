"""TENDRIL device (dosing controller), built from sheet.md alone.

Tick bookkeeping: a level driven at d.t is on the wire at d.t + 1, and an edge seen at d.t was on the wire at d.t - 3.
All variables named *_at hold wire ticks, so every range of the sheet is met between edges on the wires.
"""

OUT_LAG = 1         # from d.drive() to the wire
IN_LAG = 3          # from the wire to d.level() / d.edge()

KIND = {"dose": 0x6, "sense": 0x9, "label": 0x3, "log": 0xC}
DONE, BUSY, DENY = 0x5, 0xA, 0x9
KEEP, AGAIN, QUIT = 1, 2, 0


class Abandoned(Exception):
    """A NOD edge did not come. GRIP has already fallen and the wires are clear."""


# ---- coding ----
def crc(data, r):
    for byte in data:
        for i in range(8):
            f = (r >> 11 ^ byte >> i) & 1
            r = r << 1 & 0xFFF
            if f:
                r ^= 0x5B9
    return r


def byte_pairs(data):
    return [b >> s & 3 for b in data for s in (0, 2, 4, 6)]


def check_pairs(r):
    return [(r >> i & 1) | (r >> (i - 1) & 1) << 1 for i in (11, 9, 7, 5, 3, 1)]


def line_states(pairs):
    out, state = [], 0
    for p in pairs:
        state = (state + p) % 4
        out.append(state)
    return out


def arguments(txn):
    """Argument bytes of the order and number of data bytes in its answer."""
    kind = txn["kind"]
    if kind == "dose":
        return [txn["channel"], txn["volume"] & 0xFF, txn["volume"] >> 8], 2
    if kind == "sense":
        return [txn["channel"]], 4
    if kind == "label":
        return [ord(c) for c in txn["text"]], 0
    return [txn["start"], txn["count"]], txn["count"]


def user_data(kind, data):
    if kind == "dose":
        return data[0] | data[1] << 8
    if kind == "sense":
        temperature = data[0] | data[1] << 8
        if temperature & 0x8000:
            temperature -= 0x10000
        return [temperature, data[2] | data[3] << 8]
    if kind == "label":
        return None
    return list(data)


# ---- wires ----
def put(d, state):
    d.drive("PA", state & 1)
    d.drive("PB", state >> 1)


def let_go(d):
    d.release("PA")
    d.release("PB")


def set_at(d, name, level, tick):
    """Give the wire this level at a wire tick."""
    yield from d.until(tick - OUT_LAG)
    d.drive(name, level)
    return d.t + OUT_LAG


def step(d, nudge_at):
    """NUDGE changes at nudge_at; returns the wire tick of the NOD edge, or abandons the attempt."""
    nudge_at = yield from set_at(d, "NUDGE", 1 - d.mem["nudge"], nudge_at)
    d.mem["nudge"] ^= 1
    fall_at = nudge_at + d.span(1400, 1500, 1700)
    seen = yield from d.edge("NOD", "any", fall_at - OUT_LAG - d.t)
    if seen is not None:
        return seen - IN_LAG
    d.drive("GRIP", 0)
    fall_at = d.t + OUT_LAG
    d.mem["fall_at"] = fall_at
    for tick, name in sorted((fall_at + d.span(0, 10, 100), n) for n in ("NUDGE", "PA", "PB")):
        yield from d.until(tick - OUT_LAG)
        if name == "NUDGE":
            d.drive("NUDGE", 0)
            d.mem["nudge"] = 0
        else:
            d.release(name)
    raise Abandoned


def attempt(d, order, n_data):
    """One attempt from the rise of GRIP to its fall. Returns (code, note, data); code None: answer not usable."""
    last = order[1] >> 4 == 3
    order_check = crc(order, 0x6D2)

    d.drive("GRIP", 1)
    nudge_at = d.t + OUT_LAG + d.span(60, 120, 400)
    yield from d.sleep(5)                       # PA and PB are driven only after GRIP has risen

    for state in line_states(byte_pairs(order) + check_pairs(order_check)):
        put(d, state)
        nod_at = yield from step(d, nudge_at)
        nudge_at = nod_at + d.span(40, 90, 240)

    let_go(d)                                   # turn
    nod_at = yield from step(d, nudge_at)

    pairs, previous = [], 0                     # answer
    for _ in range(4 * (2 + n_data) + 6):
        nod_at = yield from step(d, nod_at + d.span(40, 90, 240))
        state = d.level("PA") + 2 * d.level("PB")
        pairs.append((state - previous) % 4)
        previous = state
    answer_at = nod_at

    body = pairs[:-6]
    answer = [body[i] | body[i + 1] << 2 | body[i + 2] << 4 | body[i + 3] << 6 for i in range(0, len(body), 4)]
    code, note = answer[0] >> 4, answer[1]
    if pairs[-6:] != check_pairs(crc(answer, order_check)) or answer[0] & 15 != order[0] >> 4:
        code = None
    if code == DONE:
        verdict = KEEP
    elif code == DENY or last:
        verdict = QUIT
    else:
        verdict = AGAIN

    nod_at = yield from step(d, nod_at + d.span(40, 90, 240))       # turn back

    nudge_at = nod_at + d.span(40, 90, answer_at + 540 - nod_at)    # up to the verdict deadline
    for state in line_states([verdict, 3 - verdict]):
        put(d, state)
        nod_at = yield from step(d, nudge_at)
        nudge_at = nod_at + d.span(40, 90, 240)

    let_go(d)
    d.mem["fall_at"] = yield from set_at(d, "GRIP", 0, nod_at + d.span(40, 80, 240))
    return code, note, answer[2:]


# ---- interface of softbench.py ----
def setup(d):
    d.drive("GRIP", 0)
    d.drive("NUDGE", 0)
    let_go(d)
    d.mem.update(tag=9, nudge=0, fall_at=None, rest=400)


def transact(d, txn, k):
    tag = d.mem["tag"]
    d.mem["tag"] = (tag + 1) % 16
    args, n_data = arguments(txn)
    if d.mem["fall_at"] is not None:
        yield from d.until(d.mem["fall_at"] + d.mem["rest"] - OUT_LAG)
    d.mem["rest"] = 400

    for number in range(4):
        order = [tag << 4 | KIND[txn["kind"]], number << 4 | len(args)] + args
        try:
            code, note, data = yield from attempt(d, order, n_data)
        except Abandoned:
            code = note = data = None
        if code in (DONE, DENY):
            yield from d.sleep(OUT_LAG)         # GRIP is low on the wire before the user gets the result
            return {"result": "done" if code == DONE else "denied", "tries": number + 1, "note": note,
                    "data": user_data(txn["kind"], data) if code == DONE else None}
        if number < 3:
            if code == BUSY:
                pause = d.span(64 * note, 64 * note + 200, 64 * note + 600)
            else:
                pause = d.span(400, 600, 900)
            yield from d.until(d.mem["fall_at"] + pause - OUT_LAG)
        elif code == BUSY:
            d.mem["rest"] = max(400, 64 * note)     # the pod asked for this rest; the next exchange respects it
    yield from d.sleep(OUT_LAG)
    return {"result": "lost", "tries": 4, "note": None, "data": None}
