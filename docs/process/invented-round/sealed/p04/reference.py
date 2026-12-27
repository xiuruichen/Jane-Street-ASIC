"""A correct Dramline device, with planted faults."""

FAULTS = {
    "wrong_check": "check bytes",
    "check_restarted": "check bytes",
    "late_reply": "the deadline is",
    "long_runs": "fits none of the five classes",
    "dibit_order": "head byte",
    "byte_order": "the body of the ASK",
    "skip_last": "the ASK never came",
    "answers_barred": "must not be answered",
    "refuses_least": "must send TAKE",
    "wrong_amount": "transact returned",
}

LAST = 7                        # number of the last exchange of the test


def two(v):
    return [v & 255, v >> 8]


def stir(d, data):
    p, q = d.mem["regs"]
    for x in data:
        s = (p + x) & 255
        p = ((s << 3) | (s >> 5)) & 255
        q = ((q ^ p) * 5 + 1) & 255
    d.mem["regs"] = (p, q)
    return [p, q]


def send(d, data):
    check = stir(d, data)
    if d.fault == "wrong_check":
        check[1] ^= 0x10
    d.drive("LINE", 0)
    yield from d.sleep(d.span(300, 320, 340))
    d.release("LINE")
    yield from d.sleep(d.span(52, 60, 68))
    last, low = 0, True
    for b in data + check:
        shifts = (6, 4, 2, 0) if d.fault == "dibit_order" else (0, 2, 4, 6)
        for s in shifts:
            last = (last + 1 + ((b >> s) & 3)) % 5
            if low:
                d.drive("LINE", 0)
            else:
                d.release("LINE")
            low = not low
            mid = 60 + 40 * last
            length = mid + 16 if d.fault == "long_runs" else d.span(mid - 8, mid, mid + 8)
            yield from d.sleep(length)
    d.drive("LINE", 0)
    yield from d.sleep(d.span(400, 420, 440))
    d.release("LINE")


def receive(d):
    """Returns head and body of the next message, right after its last edge."""
    yield from d.edge("LINE", "fall")
    yield from d.edge("LINE", "rise")
    t = yield from d.edge("LINE", "fall")
    last, data, size = 0, [], 3
    while len(data) < size:
        byte = 0
        for i in range(4):
            now = yield from d.edge("LINE")
            c = (now - t - 40) // 40
            byte |= ((c - last - 1) % 5) << (2 * i)
            last, t = c, now
        data.append(byte)
        size = 3 + (data[0] & 15)
    yield from d.edge("LINE", "rise")
    stir(d, data[:-2])
    return data[:-2]


def transact(d, txn, k):
    if d.fault == "skip_last" and k == LAST:
        return {"result": "barred", "reason": 0}
    want, least = txn["want"], txn["least"]
    d.mem["regs"] = (0x5A, 0xC3)
    wanted = two(want)
    if d.fault == "byte_order":
        wanted.reverse()
    yield from d.sleep(d.span(2, 600, 99_900))      # the sheet allows up to 100,000 ticks before the ASK
    yield from send(d, [0x15, txn["bay"]] + two(txn["job"]) + wanted)

    answer = yield from receive(d)
    if answer[0] == 0x41:
        if d.fault == "answers_barred":
            yield from d.sleep(d.span(80, 240, 470))
            yield from send(d, [0x61, 0])
        return {"result": "barred", "reason": answer[1]}

    lease = answer[1]
    if answer[0] == 0x21:
        result, amount, take = "full", want, True
    else:
        result, amount = "part", answer[2] | answer[3] << 8
        take = amount > least if d.fault == "refuses_least" else amount >= least
    if d.fault == "check_restarted":
        d.mem["regs"] = (0x5A, 0xC3)
    yield from d.sleep(700 if d.fault == "late_reply" else d.span(80, 240, 470))
    if not take:
        yield from send(d, [0x61, lease])
        yield from d.edge("LINE", "rise")
        return {"result": "declined", "offer": amount}
    yield from send(d, [0x53, lease] + two(amount))
    r = yield from receive(d)
    if d.fault == "wrong_amount":
        amount = want
    return {"result": result, "amount": amount, "left": r[1] | r[2] << 8, "serial": r[3] | r[4] << 8}
