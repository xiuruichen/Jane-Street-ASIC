"""A correct CAIRN device, with planted faults chosen by d.fault."""

FAULTS = {
    "wrong_check": "check cell Q",
    "short_step_high": "STEP high of pulse",
    "short_lead": "the lead from WAKE rise",
    "late_lanes": "not steady",
    "pair_order": "is right",
    "byte_order": "body cell",
    "one_direction": "is right",
    "one_herald": "number of heralds",
    "not_homed": "closing step",
    "last_left_out": "no frame was sent",
    "empty_note_sent": "nothing may be sent for an empty note",
    "empty_note_counted": "HEAD cell",
    "wrong_return": "transact returned",
}

LAST = 9                                    # the run has 10 exchanges
CODES = {"alive": 0, "reading": 1, "alarm": 2, "note": 3}
LANES = ((0, 0), (1, 0), (1, 1), (0, 1))    # position -> LA, LB


def rol(x, n):
    return ((x << n) | (x >> (8 - n))) & 255


def number(d, value, count):
    cells = [(value >> (8 * i)) & 255 for i in range(count)]
    return cells[::-1] if d.fault == "byte_order" else cells


def build(d, txn, serial):
    kind = txn["kind"]
    if kind == "alive":
        body = number(d, txn["uptime"], 3) + number(d, txn["supply"], 2)
    elif kind == "reading":
        body = [txn["channel"] << 4 | txn["places"]] + number(d, txn["value"], 3)
    elif kind == "alarm":
        body = [txn["code"]] + number(d, txn["age"], 2)
    else:
        body = list(txn["text"].encode("ascii"))
    n = len(body)
    cells = [CODES[kind] << 6 | txn["station"] << 3 | serial, (n - 1) << 4 | (16 - n)] + body
    p, q = 0x5A, 0xC3
    for c in cells:
        p = rol(p ^ c, 3)
        q = rol((q + p) & 255, 1)
    if d.fault == "wrong_check":
        q ^= 0x10
    return cells + [p, q]


def positions(d, cells):
    """Ring position for every short pulse of the frame."""
    pos, out = 0, []
    for i, c in enumerate(cells):
        shifts = (0, 2, 4, 6) if d.fault == "pair_order" else (6, 4, 2, 0)
        for s in shifts:
            v = c >> s & 3
            back = i % 2 and d.fault != "one_direction"
            pos = (pos - v if back else pos + v) % 4
            out.append(pos)
    return out


def low(d, ticks, pos):
    """STEP stays low for ``ticks``; meanwhile the lanes go to position ``pos``."""
    wait = ticks - 8 if d.fault == "late_lanes" else d.span(2, 10, 20)
    yield from d.sleep(wait)
    d.drive("LA", LANES[pos][0])
    d.drive("LB", LANES[pos][1])
    yield from d.sleep(ticks - wait)


def pulse(d, ticks):
    d.drive("STEP", 1)
    yield from d.sleep(ticks)
    d.drive("STEP", 0)


def setup(d):
    for name in ("WAKE", "STEP", "LA", "LB"):
        d.drive(name, 0)
    d.mem["serial"] = 0


def transact(d, txn, k):
    if txn["kind"] == "note" and txn["text"] == "":
        if d.fault == "empty_note_counted":
            d.mem["serial"] = (d.mem["serial"] + 1) % 8
        if d.fault != "empty_note_sent":
            yield from d.sleep(50)
            return None
        txn["text"] = " "

    serial = d.mem["serial"]
    d.mem["serial"] = (serial + 1) % 8
    cells = build(d, txn, serial)
    result = {"serial": serial, "cells": len(cells), "check": cells[-2] << 8 | cells[-1]}
    if d.fault == "wrong_return":
        result["cells"] -= 2
    yield from d.sleep(d.span(100, 500, 2000))          # loading the values
    if d.fault == "last_left_out" and k == LAST:
        return result

    d.drive("WAKE", 1)
    yield from d.sleep(500 if d.fault == "short_lead" else d.span(600, 900, 1500))
    if txn["kind"] == "alarm" and d.fault != "one_herald":
        yield from pulse(d, d.span(200, 240, 300))
        yield from d.sleep(d.span(100, 120, 160))
    yield from pulse(d, d.span(200, 240, 300))

    pos = 0
    for i, pos in enumerate(positions(d, cells)):
        yield from low(d, d.span(40, 50, 70) if i % 4 else d.span(100, 120, 160), pos)
        yield from pulse(d, 26 if d.fault == "short_step_high" else d.span(40, 50, 70))

    yield from low(d, d.span(100, 120, 160), pos if d.fault == "not_homed" else 0)
    yield from pulse(d, d.span(200, 240, 300))
    d.drive("LA", 0)
    d.drive("LB", 0)
    yield from d.sleep(d.span(100, 150, 300))
    d.drive("WAKE", 0)
    yield from d.sleep(400)                             # rest before the next frame
    return result
