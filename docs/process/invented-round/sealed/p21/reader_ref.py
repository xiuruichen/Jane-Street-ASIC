"""Stillwire reagent cartridge (the device), built from sheet.md for softbench.py."""

WIRES = ("W0", "W1", "W2", "W3")        # W0 is bit 0 of the state
FLIP = (0xE, 0xD, 0xB, 0x7)             # XOR of dibit 0..3
MARK = 0xF
DIBIT = {x: i for i, x in enumerate(FLIP)}

LAG = 3             # the device sees a wire 3 ticks late
SETTLE = 40         # from a symbol's first edge to sampling: above the skew (6), below the symbol time (100)

COMMAND_START = 0x6C3
ASK, DRAW, TUNE, TICK, NOTE = 1, 2, 3, 4, 5
FULL, CAPPED, DRAINED = 10, 11, 12


def setup(d):
    d.drive("RDY", 0)
    d.mem["limit"] = 500
    d.mem["age"] = 0
    d.mem["turn"] = 0           # rotates which wire flips first


# ---- coding ----
def crc(start, data):
    r = start
    for byte in data:
        r ^= byte
        for _ in range(8):
            r = (r >> 1) ^ 0xE59 if r & 1 else r >> 1
    return r


def word(value):
    return [value & 255, value >> 8]


def to_dibits(value, count):
    return [(value >> (2 * i)) & 3 for i in range(count)]


def from_dibits(dibits):
    return sum(v << (2 * i) for i, v in enumerate(dibits))


# ---- receiving ----
def lower_ready(d, opening):
    # 0..4 ticks cannot be reached: the edge is seen 3 ticks late, and starting this process and driving take 1 each
    yield from d.until(opening + d.span(5, 100, 400) - 1)
    d.drive("RDY", 0)


def receive(d):
    """Returns (message bytes, check field, tick of the first edge of the closing mark)."""
    state, opened, dibits = 0, False, []
    while True:
        yield from d.change(WIRES)
        first = d.t - LAG
        if not opened:
            d.spawn(lower_ready(d, first))
        yield from d.sleep(SETTLE)
        new = sum(d.level(n) << i for i, n in enumerate(WIRES))
        flips, state = state ^ new, new
        if not opened:
            opened = True
        elif flips == MARK:
            break
        elif flips in DIBIT:
            dibits.append(DIBIT[flips])
    body, check = dibits[:-6], from_dibits(dibits[-6:])
    data = [from_dibits(body[i:i + 4]) for i in range(0, len(body), 4)]
    return data, check, first


# ---- replying ----
def reply(d, closing, data, check):
    """Plans all changes as (tick on the wire, wire, level or None), then carries them out."""
    symbols = [MARK]
    for byte in data:
        symbols += [FLIP[v] for v in to_dibits(byte, 4)]
    symbols += [FLIP[v] for v in to_dibits(crc(check, data), 6)]
    symbols.append(MARK)

    plan = []
    t = closing + d.span(300, 390, 480)
    for n in WIRES:
        plan.append((closing + d.span(260, 275, t - closing), n, 0))

    state = 0
    for k, flips in enumerate(symbols):
        if k:
            t += d.span(96, 120, 144)
        state ^= flips
        turn = d.mem["turn"]
        d.mem["turn"] = turn + 1
        order = [i for i in ((turn + j) % 4 for j in range(4)) if flips >> i & 1]
        skew = d.span(0, 2, 12)
        for j, i in enumerate(order):
            if j == 0:
                late = 0
            elif j == len(order) - 1:
                late = skew
            else:
                late = d.span(0, skew // 2, skew)
            plan.append((t + late, WIRES[i], state >> i & 1))

    for i, n in enumerate(WIRES):               # t is now Q
        if state >> i & 1:
            plan.append((t + d.span(96, 120, 144), n, 0))
        plan.append((t + d.span(160, 200, 260), n, None))

    plan.sort(key=lambda e: e[0])               # stable: a wire is taken before it flips in the same tick
    for tick, n, level in plan:
        yield from d.until(tick - 1)            # what is driven now is on the wire one tick later
        if level is None:
            d.release(n)
        else:
            d.drive(n, level)
    yield from d.sleep(2)


# ---- one exchange ----
def transact(d, txn, k):
    own, stock, warmth = txn["slot"], txn["stock"], txn["warmth"]
    mem = d.mem
    d.drive("RDY", 1)
    data, check, closing = yield from receive(d)
    kind, slot, args = data[0] >> 4, data[0] & 15, data[1:]

    name, value, answer = "OTHER", None, None
    if slot == 15:
        if kind == TICK:
            mem["age"] = (mem["age"] + (args[0] | args[1] << 8)) % 65536
            name, value = "TICK", mem["age"]
    elif slot == own:
        outcome, body = FULL, None
        if kind == ASK:
            pick = args[0]
            body = []
            if pick & 1:
                body += word(stock)
            if pick & 2:
                body += [warmth]
            if pick & 4:
                body += word(mem["limit"])
            if pick & 8:
                body += word(mem["age"])
            name, value = "ASK", pick
        elif kind == DRAW:
            amount, limit = args[0] | args[1] << 8, mem["limit"]
            granted = min(amount, limit, stock)
            if amount > limit or amount > stock:
                outcome = CAPPED if limit <= stock else DRAINED
            body = word(granted) + word(stock - granted)
            name, value = "DRAW", [amount, granted]
        elif kind == TUNE:
            body = word(mem["limit"])
            mem["limit"] = args[0] | args[1] << 8
            name, value = "TUNE", mem["limit"]
        elif kind == NOTE:
            body = [len(args)]
            name, value = "NOTE", args
        if body is not None:
            answer = [outcome * 16 + own] + body

    if answer is None:
        yield from d.until(closing + 264)       # the sheet asks for at least 260
    else:
        yield from reply(d, closing, answer, check)
    return {"kind": name, "data": value, "check": check}
