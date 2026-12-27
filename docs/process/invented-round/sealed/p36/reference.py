"""A correct PLAIT device, with planted faults."""

FAULTS = {
    "wrong_check": "an intact frame was reported as damaged",
    "check_ignored": "a damaged frame was not reported as damaged",
    "opening_ignored": "a damaged frame was not reported as damaged",
    "closing_ignored": "a damaged frame was not reported as damaged",
    "extra_ignored": "a damaged frame was not reported as damaged",
    "early_return": "transact returned before the frame was over",
    "short_silence": "transact returned before the frame was over",
    "always_negative": "wrong return value",
    "digit_order": "wrong return value",
    "byte_order": "wrong return value",
    "sign_lost": "wrong return value",
    "symbols_off_by_one": "wrong return value",
    "other_station_reported": "a frame for another station must give None",
    "release_late": "RDY went low too late",
    "ready_early": "before transact was called",
    "last_left_out": "RDY did not go high",
}

LAST = 11
POSITION = {(0, 0): 0, (1, 0): 1, (1, 1): 2, (0, 1): 3}
ADD = {0: 29, 1: 101, 2: 197}


def setup(d):
    d.drive("RDY", 0)


def lower_ready(d, ticks):
    yield from d.sleep(ticks)
    d.drive("RDY", 0)


def interpret(symbols, station, fault):
    damaged = {"result": "damaged", "symbols": len(symbols) - (fault == "symbols_off_by_one")}
    before, steps = 0, []
    for p in symbols:
        steps.append((p - before) % 4)
        before = p
    if fault == "opening_ignored":
        steps[0] = 0
    if fault == "closing_ignored":
        steps[-1] = 0
    knots = [i for i, s in enumerate(steps) if s == 0]
    if knots != [0, len(steps) - 1] or len(steps) < 24:
        return damaged
    trits = [s - 1 for s in steps[1:-1]]

    def take(start, n):
        part = trits[start:start + n]
        if fault == "digit_order":
            part.reverse()
        value = 0
        for x in part:
            value = value * 3 + x
        return value

    kind, count, to, serial = take(0, 2), take(2, 2), take(4, 3), take(7, 3)
    if len(symbols) != 24 + 6 * count:
        return damaged
    end = 10 + 6 * count
    body = [take(i, 6) for i in range(10, end, 6)]
    check = [take(end, 6), take(end + 6, 6)]
    if any(b > 255 for b in body + check):
        return damaged

    turn = 2 if fault == "wrong_check" else 3
    u, v = 90, 195
    for t in trits[:end]:
        u = (u + ADD[t]) & 255
        v = ((v << turn) & 255 | v >> (8 - turn)) ^ u
        u, v = v, u
    if fault != "check_ignored" and check != [u, v]:
        return damaged
    if (kind == 0 and count != 0) or (kind == 1 and count != 3) or (kind == 2 and count != 4) \
            or (kind == 3 and count == 0):
        return damaged

    if to != 0 and to != station and fault != "other_station_reported":
        return None

    def word(i):
        low, high = body[i], body[i + 1]
        if fault == "byte_order":
            low, high = high, low
        return high * 256 + low

    head = {"to": to, "serial": serial}
    if kind == 0:
        return {"result": "alive", **head}
    if kind == 1:
        load = word(0)
        if (load >= 32768 and fault != "sign_lost") or fault == "always_negative":
            load -= 65536
        return {"result": "load", **head, "load": load, "sway": body[2]}
    if kind == 2:
        return {"result": "limit", **head, "low": word(0), "high": word(2)}
    if kind == 3:
        return {"result": "note", **head, "text": "".join(chr(b) for b in body)}
    return {"result": "unknown", **head, "kind": kind}


def transact(d, txn, k):
    if d.fault == "last_left_out" and k == LAST:
        return None
    yield from d.sleep(d.span(800, 2000, 5000))         # the values are handed over
    d.drive("RDY", 1)
    yield from d.edge("CK", "rise")
    d.spawn(lower_ready(d, 500 if d.fault == "release_late" else d.span(2, 60, 280)))
    symbols = []
    while True:
        symbols.append(POSITION[d.level("SA"), d.level("SB")])
        if d.fault in ("early_return", "extra_ignored"):
            result = interpret(symbols, txn["station"], None)
            if result is None or result["result"] != "damaged":     # intact so far
                if d.fault == "extra_ignored":                      # waits for the silence, but looks no more
                    while (yield from d.edge("CK", "rise", 600)) is not None:
                        pass
                return result
        yield from d.edge("CK", "fall")
        quiet = 300 if d.fault == "short_silence" else d.span(410, 600, 780)
        if (yield from d.edge("CK", "rise", quiet)) is None:
            break
    if d.fault == "ready_early":
        d.drive("RDY", 1)
    return interpret(symbols, txn["station"], d.fault)
