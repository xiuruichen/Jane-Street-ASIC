"""A correct TENDRIL controller, with planted faults."""

FAULTS = {
    "wrong_check": "check field of the order",
    "late_verdict": "deadline",
    "fast_step": "ticks after NOD",
    "pair_order": "byte of the order",
    "volume_order": "volume",
    "skip_last": "never started",
    "repeat_denied": "verdict is AGAIN",
    "accept_damaged": "verdict is KEEP",
    "deny_damaged": "verdict is QUIT",
    "busy_damaged": "pause was too long",
    "accept_wrong_tag": "verdict is KEEP",
    "deny_wrong_tag": "verdict is QUIT",
    "busy_wrong_tag": "pause was too long",
    "three_attempts":"verdict is QUIT",
    "fifth_attempt": "another attempt",
    "busy_ignored": "pause was too short",
    "late_release": "not released",
    "impatient": "abandoned the attempt",
    "unconfirmed_done": "had to repeat the order",
    "unconfirmed_denied": "had to repeat the order",
    "unconfirmed_busy": "pause was too long",
    "unsigned_temperature":"'data' in the return value",
}

LAG = 3
KIND = {"dose": 0x6, "sense": 0x9, "label": 0x3, "log": 0xC}
DONE, BUSY, DENY, GARBLED = 0x5, 0xA, 0x9, 0x6
QUIT, KEEP, AGAIN = 0, 1, 2


class Stall(Exception):
    pass


def crc(data, reg):
    for byte in data:
        for i in range(8):
            top = reg >> 11 & 1
            reg = (reg << 1) & 0xFFF
            if top != (byte >> i & 1):
                reg ^= 0x5B9
    return reg


def check_pairs(c):
    return [(c >> i & 1) + 2 * (c >> (i - 1) & 1) for i in (11, 9, 7, 5, 3, 1)]


def setup(d):
    d.drive("GRIP", 0)
    d.drive("NUDGE", 0)
    d.release("PA")
    d.release("PB")
    d.mem.update(tag=9, fall=None)


def step(d, s, tick):
    """NUDGE edge on the wire at the given tick, then wait for NOD. s["nod"] is the tick of the NOD edge."""
    yield from d.until(tick - 1)
    s["level"] ^= 1
    d.drive("NUDGE", s["level"])
    limit = 1000 if d.fault == "impatient" else d.span(1400, 1500, 1700)
    seen = yield from d.wait("NOD", s["level"], limit)
    if seen is None:
        raise Stall
    s["nod"] = seen - LAG


def put(d, line):
    d.drive("PA", line & 1)
    d.drive("PB", line >> 1)


def judge_answer(d, body, check, start, tag, n):
    """Returns (verdict, outcome)."""
    again = QUIT if n == (2 if d.fault == "three_attempts" else 3) else AGAIN
    code = body[0] >> 4
    no_check = {"accept_damaged": DONE, "deny_damaged": DENY, "busy_damaged": BUSY}.get(d.fault) == code
    no_tag = {"accept_wrong_tag": DONE, "deny_wrong_tag": DENY, "busy_wrong_tag": BUSY}.get(d.fault) == code
    if check != crc(body, start) and not no_check:
        return again, "failed"
    if body[0] & 15 != tag and not no_tag:
        return again, "failed"
    if code == DONE:
        return KEEP, "done"
    if code == DENY:
        return (AGAIN if d.fault == "repeat_denied" else QUIT), "denied"
    if code == BUSY:
        return again, "busy"
    return again, "failed"


def attempt(d, s, order, size, tag, n):
    """From the first step to the last. Returns (outcome, answer bytes)."""
    check = crc(order, 0x6D2)
    shifts = (6, 4, 2, 0) if d.fault == "pair_order" else (0, 2, 4, 6)
    pairs = [b >> x & 3 for b in order for x in shifts]
    pairs += check_pairs(check ^ 1 if d.fault == "wrong_check" else check)

    line = 0
    for i, p in enumerate(pairs):
        line = (line + p) % 4
        put(d, line)
        yield from step(d, s, s["nod"] + (d.span(60, 120, 400) if i == 0 else d.span(40, 90, 240)))

    tick = s["nod"] + d.span(40, 90, 240)
    if d.fault == "late_release":
        yield from d.until(tick - 6)
    d.release("PA")
    d.release("PB")
    yield from step(d, s, tick)

    got, line = [], 0
    for i in range(4 * (2 + size) + 6):
        gap = 20 if d.fault == "fast_step" and i == 5 else d.span(40, 90, 240)
        yield from step(d, s, s["nod"] + gap)
        now = d.level("PA") + 2 * d.level("PB")
        got.append((now - line) % 4)
        line = now
    end = s["nod"]
    body = [got[i] | got[i + 1] << 2 | got[i + 2] << 4 | got[i + 3] << 6 for i in range(0, 4 * (2 + size), 4)]
    received = 0
    for p in got[-6:]:
        received = received << 2 | (p & 1) << 1 | p >> 1
    verdict, outcome = judge_answer(d, body, received, check, tag, n)
    s["unconfirmed"] = outcome, body

    yield from step(d, s, end + d.span(40, 90, 240))
    put(d, verdict)
    tick = min(s["nod"] + d.span(40, 90, 240), end + 540)
    if d.fault == "late_verdict":
        tick = end + 700
    yield from step(d, s, tick)
    put(d, 3)
    yield from step(d, s, s["nod"] + d.span(40, 90, 240))
    yield from d.until(s["nod"] + d.span(40, 80, 240) - 1)
    return outcome, body


def transact(d, txn, k):
    tag = d.mem["tag"]
    d.mem["tag"] = (tag + 1) % 16
    if d.fault == "skip_last" and k == 8:
        yield from d.sleep(100)
        return {"result": "lost", "tries": 4, "note": None, "data": None}

    kind = txn["kind"]
    if kind == "dose":
        volume = [txn["volume"] & 255, txn["volume"] >> 8]
        if d.fault == "volume_order":
            volume.reverse()
        args, size = [txn["channel"]] + volume, 2
    elif kind == "sense":
        args, size = [txn["channel"]], 4
    elif kind == "label":
        args, size = [ord(c) for c in txn["text"]], 0
    else:
        args, size = [txn["start"], txn["count"]], txn["count"]

    pause = d.span(400, 600, 900)
    n = 0
    while True:
        if d.mem["fall"] is not None:
            yield from d.until(d.mem["fall"] + pause - 1)
        d.drive("GRIP", 1)
        s = {"level": 0, "nod": d.t + 1}
        try:
            outcome, body = yield from attempt(d, s, [tag << 4 | KIND[kind], n << 4 | len(args)] + args, size, tag, n)
        except Stall:
            outcome, body = "failed", None
            if "unconfirmed" in s and d.fault == "unconfirmed_" + s["unconfirmed"][0]:
                outcome, body = s["unconfirmed"]
        d.drive("GRIP", 0)
        d.mem["fall"] = d.t + 1
        yield from d.sleep(d.span(1, 10, 90))
        d.drive("NUDGE", 0)
        d.release("PA")
        d.release("PB")
        yield from d.sleep(5)

        if outcome == "denied":
            return {"result": "denied", "tries": n + 1, "note": body[1], "data": None}
        if outcome == "done":
            break
        n += 1
        if n >= (5 if d.fault == "fifth_attempt" else 4):
            return {"result": "lost", "tries": n, "note": None, "data": None}
        pause = d.span(400, 600, 900)
        if outcome == "busy":
            pause = 410 if d.fault == "busy_ignored" else 64 * body[1] + d.span(0, 200, 600)

    data = body[2:]
    if kind == "dose":
        value = data[0] | data[1] << 8
    elif kind == "sense":
        temp = data[0] | data[1] << 8
        if temp >= 0x8000 and d.fault != "unsigned_temperature":
            temp -= 0x10000
        value = [temp, data[2] | data[3] << 8]
    elif kind == "label":
        value = None
    else:
        value = data
    return {"result": "done", "tries": n + 1, "note": body[1], "data": value}
