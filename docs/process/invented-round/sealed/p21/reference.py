"""A correct Stillwire cartridge, with planted faults."""

W = ("W0", "W1", "W2", "W3")
LAG = 3                 # the device sees every wire this much late
LAST = 11               # index of the last exchange, only for the fault "skip_last"

FAULTS = {
    "bad_check": "check field",
    "unchained_check": "check field",
    "late_reply": "deadline",
    "slow_symbols": "lasts longer",
    "dibit_order": "check field",
    "byte_order": "wrong data",
    "skip_last": "never took place",
    "answers_tick": "must not be answered",
    "obeys_other_slot": "wrong data",
    "late_release": "did not release",
    "late_ready_low": "RDY did not go low",
    "wrong_return": "transact returned",
    "narrow_limit": "wrong data",
    "narrow_age": "expected",
    "early_return_silent": "transact returned before",
    "early_return_reply": "transact returned before",
}


def crc(data, reg):
    for byte in data:
        reg ^= byte
        for _ in range(8):
            reg = (reg >> 1) ^ 0xE59 if reg & 1 else reg >> 1
    return reg


def setup(d):
    d.drive("RDY", 0)
    d.mem["limit"], d.mem["age"] = 500, 0


def lower_ready(d, first):
    delay = 700 if d.fault == "late_ready_low" else d.span(10, 100, 400)
    yield from d.until(first + delay - 1)
    d.drive("RDY", 0)


def receive(d):
    """Returns the first edge of the closing mark, the message bytes and the check field."""
    old, dibits, first = 0, [], True
    while True:
        yield from d.change(W)
        t0 = d.t - LAG
        if first:
            d.spawn(lower_ready(d, t0))
        yield from d.sleep(12)
        new = sum(d.level(n) << i for i, n in enumerate(W))
        flips = old ^ new
        old = new
        if flips == 15:
            if not first:
                break
            first = False
        else:
            dibits.append({14: 0, 13: 1, 11: 2, 7: 3}[flips])
    value = [sum(x << 2 * i for i, x in enumerate(dibits[p:p + 4])) for p in range(0, len(dibits) - 6, 4)]
    return t0, value, sum(x << 2 * i for i, x in enumerate(dibits[-6:]))


def reply(d, close, data, start):
    field = crc(data, 0x6C3 if d.fault == "unchained_check" else start)
    if d.fault == "bad_check":
        field ^= 0x010
    order = (3, 2, 1, 0) if d.fault == "dibit_order" else (0, 1, 2, 3)
    dibits = [byte >> 2 * i & 3 for byte in data for i in order] + [field >> 2 * i & 3 for i in range(6)]
    yield from d.until(close + d.span(260, 275, 290) - 1)
    for n in W:
        d.drive(n, 0)
    tick = close + (560 if d.fault == "late_reply" else d.span(300, 390, 480))
    state, end = 0, tick
    for m in [15] + [15 ^ (1 << x) for x in dibits] + [15]:
        flips = [i for i in range(4) if m >> i & 1]
        state ^= m
        yield from d.until(tick - 1)
        for i in flips[:-1]:
            d.drive(W[i], state >> i & 1)
        yield from d.until(tick + d.span(0, 2, 12) - 1)
        d.drive(W[flips[-1]], state >> flips[-1] & 1)
        end = tick
        tick += 170 if d.fault == "slow_symbols" else d.span(96, 120, 144)
    yield from d.until(end + d.span(96, 120, 144) - 1)
    for n in W:
        d.drive(n, 0)
    yield from d.until(end + (330 if d.fault == "late_release" else d.span(160, 200, 260)) - 1)
    for n in W:
        d.release(n)


def transact(d, txn, k):
    if d.fault == "skip_last" and k == LAST:
        return None
    yield from d.sleep(40)
    d.drive("RDY", 1)
    close, msg, check = yield from receive(d)

    def pair(v):
        return [v >> 8, v & 255] if d.fault == "byte_order" else [v & 255, v >> 8]

    kind, to, body = msg[0] >> 4, msg[0] & 15, msg[1:]
    word = body[0] + (body[1] << 8 if len(body) > 1 else 0)
    slot, stock, mem = txn["slot"], txn["stock"], d.mem
    ok, answer = 0xA0 + slot, None
    if to not in (slot, 15):
        name, data = "OTHER", None
        if d.fault == "obeys_other_slot" and kind == 3:
            mem["limit"] = word
    elif kind == 1:
        name, data = "ASK", body[0]
        answer = [ok]
        if data & 1:
            answer += pair(stock)
        if data & 2:
            answer += [txn["warmth"]]
        if data & 4:
            answer += pair(mem["limit"])
        if data & 8:
            answer += pair(mem["age"])
    elif kind == 2:
        limit = mem["limit"]
        granted = min(word, limit, stock)
        outcome = 10 if granted == word else 11 if limit <= stock else 12
        name, data = "DRAW", [word, granted]
        answer = [outcome * 16 + slot] + pair(granted) + pair(stock - granted)
    elif kind == 3:
        name, data = "TUNE", word
        answer = [ok] + pair(mem["limit"])
        mem["limit"] = word & 0x7FF if d.fault == "narrow_limit" else word
    elif kind == 4:
        mem["age"] = (mem["age"] + word) & (0x1FF if d.fault == "narrow_age" else 0xFFFF)
        name, data = "TICK", mem["age"]
        if d.fault == "answers_tick":
            answer = [ok]
    else:
        name, data = "NOTE", body
        answer = [ok, len(body)]

    if answer is None:
        if d.fault != "early_return_silent":
            yield from d.until(close + 300)
    elif d.fault == "early_return_reply":
        d.spawn(reply(d, close, answer, check))
    else:
        yield from reply(d, close, answer, check)
        yield from d.sleep(20)
    if d.fault == "wrong_return":
        check ^= 1
    return {"kind": name, "data": data, "check": check}
