"""A correct CASKET dispensing head, with planted faults."""

FAULTS = {
    "bad_check": "check field",
    "late_reply": "later than the deadline",
    "early_reply": "earlier than",
    "slow_cells": "whole number of cells",
    "bit_order": "the field",
    "nibble_order": "the field",
    "skip_last": "no ASK",
    "answer_refuse": "must stay silent",
    "third_again": "must stay silent",
    "ignore_hinge": "AGAIN was due",
    "ignore_start": "AGAIN was due",
    "drop_cells": "AGAIN was due",
    "ignore_closing": "AGAIN was due",
    "refuse_before_stale": "returned result",
    "wrong_return": "returned amount",
}

COUNT = 9                     # exchanges in a run, needed only for the fault skip_last
ASK, OFFER, REFUSE, TAKE, PASS, AGAIN = 0x9, 0x6, 0xA, 0x3, 0xC, 0x5
QUADS = {OFFER: 15, REFUSE: 6}


def split(value, n):
    return [(value >> (4 * i)) & 15 for i in range(n - 1, -1, -1)]


def join(nibs):
    out = 0
    for v in nibs:
        out = out * 16 + v
    return out


def crc(nibs):
    reg = 0x6B5
    for v in nibs:
        for i in range(4):
            reg = (reg << 1) ^ (0x9D3 if ((reg >> 11) ^ (v >> i)) & 1 else 0)
            reg &= 0xFFF
    return reg


def setup(d):
    d.release("LINE")


def send(d, nibs):
    """Send one message; returns the tick of its last edge."""
    if d.fault == "bit_order":
        nibs = [int(f"{v:04b}"[::-1], 2) for v in nibs]
    check = crc(nibs)
    if d.fault == "bad_check":
        check ^= 0x010
    cells = [0] * 7 + [1]
    for v in nibs + split(check, 3):
        a, b, c, e = (v >> 0) & 1, (v >> 1) & 1, (v >> 2) & 1, (v >> 3) & 1
        cells += [a, b, 1 - b, c, e]
    cells += [1, 0]
    cell = 74 if d.fault == "slow_cells" else 60
    i = 0
    while i < len(cells):
        n = 1
        while i + n < len(cells) and cells[i + n] == cells[i]:
            n += 1
        if cells[i]:
            d.release("LINE")
        else:
            d.drive("LINE", 0)
        yield from d.sleep(d.span(n * cell - 5, n * cell, n * cell + 5))
        i += n
    d.release("LINE")
    return d.t + 1


def receive(d):
    """Returns (nibbles or None if damaged, tick of the last edge), or None if nothing came."""
    t = yield from d.edge("LINE", "fall", 2010)
    if t is None:
        return None
    level, runs = 0, []
    while True:
        u = yield from d.edge("LINE", "any", 362 if level else 1000)
        if u is None:
            break
        runs.append((level, (u - t + 30) // 60))
        t, level = u, 1 - level
    return decode(d, runs), t - 3


def decode(d, runs):
    if not runs or (runs[0] != (0, 8) and d.fault != "ignore_start"):
        return None
    cells = []
    for level, n in runs[1:]:
        cells += [level] * n
    if len(cells) < 3 or cells[0] != 1 or (cells[-2:] != [1, 0] and d.fault != "ignore_closing"):
        return None
    spare = (len(cells) - 3) % 5
    if spare and d.fault != "drop_cells":
        return None
    nibs = []
    for i in range(1, len(cells) - 2 - spare, 5):
        a, b, hinge, c, e = cells[i:i + 5]
        if hinge == b and d.fault != "ignore_hinge":
            return None
        nibs.append(a + 2 * b + 4 * c + 8 * e)
    if len(nibs) < 4 or crc(nibs[:-3]) != join(nibs[-3:]) or QUADS.get(nibs[0]) != len(nibs):
        return None
    return nibs


def reply(d, last, nibs):
    wait = d.span(410, 500, 590)
    if d.fault == "late_reply":
        wait = 700
    if d.fault == "early_reply":
        wait = 375
    yield from d.until(last + wait - 1)
    yield from send(d, nibs)


def transact(d, txn, k):
    tag, want, least = txn["tag"], txn["want"], txn["least"]
    out = {"result": "silent", "amount": None, "stock": None, "token": None, "reason": None, "again": 0}
    if d.fault == "skip_last" and k == COUNT - 1:
        return out
    numbers = split(want, 3) + split(least, 3)
    if d.fault == "nibble_order":
        numbers = split(want, 3)[::-1] + split(least, 3)[::-1]
    yield from d.sleep(d.span(20, 100, 400))
    yield from send(d, [ASK, tag] + split(txn["item"], 2) + numbers)
    while True:
        got = yield from receive(d)
        if got is None:
            return out
        nibs, last = got
        if nibs is not None:
            break
        if out["again"] == 2:
            if d.fault == "third_again":
                yield from reply(d, last, [AGAIN, tag, 3])
            out["result"] = "damaged"
            yield from d.sleep(620)
            return out
        out["again"] += 1
        yield from reply(d, last, [AGAIN, tag, out["again"]])

    if nibs[1] != tag and not (d.fault == "refuse_before_stale" and nibs[0] == REFUSE):
        out["result"] = "stale"
    elif nibs[0] == REFUSE:
        out["result"], out["reason"] = "refused", nibs[2]
        if d.fault == "answer_refuse":
            yield from reply(d, last, [PASS, tag] + split(least, 3))
    else:
        grant, stock, token = join(nibs[2:5]), join(nibs[5:8]), join(nibs[8:12])
        out["stock"], out["token"] = stock, token
        if grant >= least:
            amount = min(want, grant)
            yield from reply(d, last, [TAKE, tag] + split(amount, 3) + split((token + amount) % 65536, 4))
            out["result"], out["amount"] = "taken", grant if d.fault == "wrong_return" else amount
        else:
            yield from reply(d, last, [PASS, tag] + split(least - grant, 3))
            out["result"], out["amount"] = "passed", 0
    yield from d.sleep(620)
    return out
