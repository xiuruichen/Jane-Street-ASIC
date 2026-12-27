"""A correct HAGGLE device, with planted faults."""

FAULTS = {
    "bad_check": "wrong check field",
    "late_reaction": "too late",
    "early_reaction": "too early",
    "slow_cells": "more than 8 ticks away",
    "pair_order": "should be the bytes",
    "skip_last": "no ASK was sent",
    "answers_deny": "a DENY must not be answered",
    "second_again": "after the one AGAIN must not be answered",
    "ignores_parity": "AGAIN",
    "limit_exclusive": "should be the bytes",
    "meter_swapped": "returned meter",
    "damaged_as_silent": "returned result",
}

LINE = "LINE"
TRIPLETS = ["011", "001", "101", "110"]
LAST = 11


def parity(x):
    return bin(x).count("1") & 1


def rotl(n, s):
    s %= 4
    return ((n << s) | (n >> (4 - s))) & 15


def check(body):
    padded = list(body) + [0] * (4 - len(body))
    rows, up, down = 0, 0, 15
    for r in range(8):
        n = padded[r // 2] >> (0 if r % 2 else 4) & 15
        rows |= (1 - parity(n)) << r
        up ^= rotl(n, -r)
        down ^= rotl(n, r)
    return [rows, up * 16 + down]


def send(d, body):
    data = list(body) + check(body)
    if d.fault == "bad_check":
        data[-1] ^= 0x10
    shifts = (0, 2, 4, 6) if d.fault == "pair_order" else (6, 4, 2, 0)
    cell = 61 if d.fault == "slow_cells" else 60
    cells = "000011" + "".join(TRIPLETS[b >> s & 3] for b in data for s in shifts) + "01"
    t0 = d.t
    d.drive(LINE, 0)
    for m in range(1, len(cells)):
        if cells[m] != cells[m - 1]:
            yield from d.until(t0 + m * cell + d.span(-8, 0, 8))
            if cells[m] == "1":
                d.release(LINE)
            else:
                d.drive(LINE, 0)
    yield from d.sleep(10)                      # until the device sees its own release


def listen(d):
    """Returns "silent", "damaged" or the four bytes before the check."""
    t0 = yield from d.wait(LINE, 0, 800)
    if t0 is None:
        return "silent"
    cells = ""
    for c in range(79):
        yield from d.until(t0 + 60 * c + 30)
        cells += str(d.level(LINE))
    yield from d.wait(LINE, 1, 200)
    data = []
    for b in range(6):
        v = 0
        for q in range(4):
            at = 6 + 12 * b + 3 * q
            if cells[at:at + 3] not in TRIPLETS:
                return "damaged"
            v = v * 4 + TRIPLETS.index(cells[at:at + 3])
        data.append(v)
    if check(data[:4]) != data[4:] and d.fault != "ignores_parity":
        return "damaged"
    return data[:4]


def react(d, body):
    if d.fault == "early_reaction":
        yield from d.sleep(d.span(5, 10, 20))
    else:
        # seen 3 ticks late, and visible 1 tick after the drive: 40 to 150 ticks on the wire
        yield from d.sleep(d.span(36, 90, 146) + (130 if d.fault == "late_reaction" else 0))
    yield from send(d, body)


def hear(d, tag, stage, out):
    """Listen, and ask for one repeat in the whole exchange."""
    while True:
        got = yield from listen(d)
        if got != "damaged":
            return got
        if out["again"] and d.fault != "second_again":
            return got
        out["again"] = 1
        yield from react(d, [0x70 | tag, stage])


def setup(d):
    d.release(LINE)


def transact(d, txn, k):
    out = {"result": None, "again": 0, "power": None, "price": None, "meter": None, "reason": None, "retry": None}
    if d.fault == "skip_last" and k == LAST:
        out["result"] = "silent"
        return out
    out["result"] = yield from bargain(d, txn, out)
    if d.fault == "damaged_as_silent" and out["result"] == "damaged":
        out["result"] = "silent"
    return out


def bargain(d, txn, out):
    tag = txn["tag"]
    yield from send(d, [0x10 | tag, txn["load"], txn["want"], txn["hold"]])
    got = yield from hear(d, tag, 1, out)
    if isinstance(got, str):
        return got
    if got[0] == 0xB0 | tag:
        out["reason"], out["retry"] = got[1], got[2] + 256 * got[3]
        if d.fault == "answers_deny":
            yield from react(d, [0x40 | tag, 1])
        return "denied"
    if got[0] != 0x80 | tag:
        return "foreign"
    _, out["power"], out["price"], ticket = got
    small = out["power"] < txn["floor"]
    dear = out["price"] > txn["limit"] or (d.fault == "limit_exclusive" and out["price"] == txn["limit"])
    if small or dear:
        yield from react(d, [0x40 | tag, small + 2 * dear])
        return "dropped"
    yield from react(d, [0x20 | tag, (ticket + txn["load"]) & 255])
    got = yield from hear(d, tag, 2, out)
    if isinstance(got, str):
        return got
    if got[0] != 0xD0 | tag or got[1] != ticket:
        return "foreign"
    out["meter"] = got[2] + 256 * got[3]
    if d.fault == "meter_swapped":
        out["meter"] = got[3] + 256 * got[2]
    return "sealed"
