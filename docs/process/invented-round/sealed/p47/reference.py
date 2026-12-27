"""A correct Hearthline device (heater tile), with planted faults."""

FAULTS = {
    "wrong_seam": "seam",
    "wrong_guard": "guard pair",
    "late_reply": "reply start",
    "slow_beat": "ticks into a cell",
    "bit_order": "reply byte",
    "byte_order": "value",
    "last_left_out": "did not take place",
    "answers_foreign": "must not be answered",
    "answers_broadcast": "must not be answered",
    "answers_damaged": "must not be answered",
    "wrong_return": "transact returned",
    "ready_late": "READY went low",
    "holds_line": "let go of LINE",
    "nudge_high_done": "outcome",
    "ignores_broadcast": "transact returned",
    "ignores_closing": "must not be answered",
    "returns_early": "before the exchange was over",
}

LAST = 11                       # number of the last exchange, for the fault "last_left_out"
BYTES = (3, 4, 3, 4)            # data bytes of a request, by type


def setup(d):
    d.drive("READY", 0)


def odd(x):
    return bin(x).count("1") % 2


def to_cells(data, g1, g0, fault=None):
    seam = 0
    for i, x in enumerate(data):
        seam ^= (x << i | x >> (8 - i)) & 255
    if fault == "wrong_seam":
        seam ^= 0x10
    bits, guards = [], []
    for i, x in enumerate(data + [seam]):
        g1, g0 = odd(x & 0xDB) ^ g0, odd(x & 0x6D) ^ g1
        order = range(8) if fault == "bit_order" else range(7, -1, -1)
        bits += [x >> j & 1 for j in order]
        flip = 1 if fault == "wrong_guard" and i == 1 else 0
        bits += [g1 ^ flip, g0 ^ flip]
        guards += [g1, g0]
    bits.append(sum(guards) % 2)
    cells = (len(bits) + 1) // 2
    bits.append((sum(bits) + cells + 1) % 2)
    return [(bits[i], bits[i + 1]) for i in range(0, len(bits), 2)]


def ready_low(d, wait):
    yield from d.sleep(wait)
    d.drive("READY", 0)


def receive(d):
    """Returns (cells or None if damaged by its form, tick of the closing edge)."""
    yield from d.edge("LINE", "rise")
    d.spawn(ready_low(d, 900 if d.fault == "ready_late" else d.span(4, 60, 390)))
    yield from d.edge("LINE", "fall")
    opening = yield from d.edge("LINE", "rise")
    cells, total = [], None
    while total is None or len(cells) < total:
        a = b = 0
        while True:
            t = yield from d.edge("LINE", "any", opening + 240 - d.t)
            if t is None:
                return None, d.t
            if t - opening < 90:
                a = 1
            elif t - opening < 150:
                b = 1
            else:
                break
        cells.append((a, b))
        opening = t
        if total is None:
            total = 5 * (BYTES[2 * a + b] + 1) + 1
    if d.level("LINE") and d.fault == "ignores_closing":
        cells[-1] = (cells[-1][0], 1 - cells[-1][1])    # takes k0 as if it were right
        yield from quiet(d)
        return cells, d.t
    return (None if d.level("LINE") else cells), opening


def send(d, cells, closing):
    """Sends a reply; ``closing`` is the tick at which the device saw the request's closing edge."""
    # seen 3 ticks late, and a new level is on the wire 1 tick later: 4 ticks in all
    yield from d.until(closing + d.span(120, 140, 156) - 4)
    d.drive("LINE", 0)
    yield from d.until(closing + (560 if d.fault == "late_reply" else d.span(160, 300, 480)) - 4)
    d.drive("LINE", 1)
    at = d.t + d.span(232, 240, 248)
    yield from d.until(at)
    d.drive("LINE", 0)
    at += d.span(112, 120, 128)
    yield from d.until(at)
    level = 0
    slow = d.fault == "slow_beat"
    for a, b in cells:
        level ^= 1
        d.drive("LINE", level)
        ta, tb, tn = d.span(52, 60, 68), d.span(112, 120, 128), d.span(172, 180, 188)
        if slow:
            ta, tb, tn = 75, 150, 225
        if a:
            yield from d.until(at + ta)
            level ^= 1
            d.drive("LINE", level)
        if b:
            yield from d.until(at + tb)
            level ^= 1
            d.drive("LINE", level)
        at += tn
        yield from d.until(at)
    d.drive("LINE", 0)
    yield from d.sleep(200 if d.fault == "holds_line" else d.span(20, 50, 100))
    d.release("LINE")


def quiet(d):
    """Waits until LINE has been low for 300 ticks."""
    while d.fault != "returns_early":
        yield from d.wait("LINE", 0)
        if (yield from d.edge("LINE", "rise", 304)) is None:
            return


def transact(d, txn, k):
    own, readings, setpoint, ceiling = txn["address"], txn["readings"], txn["setpoint"], txn["ceiling"]
    silent = {"event": "damaged", "type": None, "ticket": None, "argument": None, "setpoint": setpoint}
    if d.fault == "last_left_out" and k == LAST:
        yield from d.sleep(1000)
        return silent
    yield from d.sleep(d.span(800, 1500, 4000))         # the values arrive
    d.drive("READY", 1)
    cells, closing = yield from receive(d)

    data = []
    if cells is not None:
        for i in range(0, len(cells) - 6, 5):
            x = 0
            for a, b in cells[i:i + 4]:
                x = 4 * x + 2 * a + b
            data.append(x)
        if to_cells(data, 1, 0) != cells:
            cells = None
    if cells is None:
        if d.fault == "answers_damaged":
            yield from quiet(d)
            yield from send(d, to_cells([own, 0, 0, 0], 0, 1), d.t)
        yield from quiet(d)
        return silent

    kind, address, ticket = data[0] >> 6, data[0] & 63, data[1]
    foreign = address != own if d.fault == "ignores_broadcast" else address not in (own, 63)
    if foreign and d.fault != "answers_foreign":
        yield from quiet(d)
        return dict(silent, event="foreign")

    argument = data[2] if len(data) == 3 else data[2] << 8 | data[3]
    outcome, mask, after = 0, [], setpoint
    if kind == 0:
        value = readings[argument & 3]
    elif kind == 1:
        if argument <= ceiling:
            value = after = argument
        else:
            outcome, value = 2, ceiling
    elif kind == 2:
        if argument > 127:
            argument -= 256
        value = setpoint + argument
        if value < 0:
            outcome, value = 1, 0
        elif value > ceiling:
            outcome, value = 0 if d.fault == "nudge_high_done" else 1, ceiling
        after = value
    else:
        value = max(readings)
        mask = [sum(1 << i for i in range(4) if readings[i] >= argument)]

    if address != 63 or d.fault == "answers_broadcast":
        pair = [value >> 8, value & 255]
        if d.fault == "byte_order":
            pair.reverse()
        reply = [outcome << 6 | own, ticket] + mask + pair
        yield from send(d, to_cells(reply, 0, 1, d.fault), closing)
    else:
        yield from quiet(d)
    if d.fault == "wrong_return":
        after ^= 1
    return {"event": "broadcast" if address == 63 else "answered", "type": kind, "ticket": ticket,
            "argument": argument, "setpoint": after}
