"""A correct Triptych head, with planted faults."""

ASK = ("ASK0", "ASK1", "ASK2")
SAY = ("SAY0", "SAY1", "SAY2")
OPEN, JOIN, CLOSE = 1, 2, 4
DIGIT = (3, 6, 5, 7)
LAST = 11

FAULTS = {
    "bad_check": "the check",
    "late_reply": "deadline",
    "slow_symbols": "spacing",
    "skewed_wires": "within 6 ticks",
    "digit_order": "wrong reply field",
    "byte_order": "wrong reply field",
    "skip_last": "RDY",
    "ready_stays": "RDY",
    "answer_all": "must not be answered",
    "answer_damaged": "must not be answered",
    "answer_foreign": "must not be answered",
    "store_damaged": "wrong reply field",
    "wrong_return": "returned",
    "answer_refused_all": "must not be answered",
    "refused_all_unreported": "returned",
    "old_byte_zero": "wrong reply field",
    "store_refused": "wrong reply field",
}


def setup(d):
    for n in SAY + ("RDY",):
        d.drive(n, 0)
    d.mem.update(ask=0, say=0, note=[0] * 16)


def mix(pq, data):
    p, q = pq
    for b in data:
        p ^= b
        p = (p << 3 | p >> 5) & 255
        q = (q + p) & 255
        q = (q << 1 | q >> 7) & 255
    return p, q


def drop_ready(d):
    yield from d.sleep(d.span(2, 100, 380))
    d.drive("RDY", 0)


def receive(d, fresh):
    """One message. Returns its symbols (without CLOSE if it broke off) and the tick at which the last one was seen."""
    symbols, seen, limit = [], 0, None
    while True:
        if (yield from d.change(ASK, limit)) is None:
            return symbols, seen
        seen = d.t
        if fresh and not symbols and d.fault != "ready_stays":
            d.spawn(drop_ready(d))
        yield from d.sleep(12)
        state = sum(d.level(n) << j for j, n in enumerate(ASK))
        symbols.append(state ^ d.mem["ask"])
        d.mem["ask"] = state
        if symbols[-1] == CLOSE:
            return symbols, seen
        limit = d.span(110, 200, 450)


def parse(symbols):
    """Returns (header and payload bytes, check bytes), or None if the layout is wrong."""
    if len(symbols) < 2 or symbols[0] != OPEN or symbols[-1] != CLOSE:
        return None
    parts = [[]]
    for m in symbols[1:-1]:
        if m == JOIN:
            parts.append([])
        elif m in DIGIT:
            parts[-1].append(DIGIT.index(m))
        else:
            return None
    if len(parts) != 3 or len(parts[0]) != 8 or len(parts[2]) != 8 or len(parts[1]) % 4:
        return None
    top, data, chk = ([sum(p[i + j] << 2 * j for j in range(4)) for i in range(0, len(p), 4)] for p in parts)
    if top[1] >> 4 != len(data):
        return None
    return top + data, tuple(chk)


def act(d, txn, kind, data):
    """Returns (reason of refusal or 0, payload of the reply)."""
    def word(v):
        return [v >> 8, v & 255] if d.fault == "byte_order" else [v & 255, v >> 8]

    note, n = d.mem["note"], len(data)
    if kind == 1 and n == 0:
        return 0, word(txn["position"]) + [txn["temperature"] & 255, txn["flags"]]
    if kind == 2 and n == 3:
        target = data[0] + 256 * data[1]
        if target < txn["low"] or target > txn["high"]:
            return 2, [2]
        return 0, word(abs(target - txn["position"]))
    if kind == 3 and 2 <= n <= 9:
        at = data[0]
        if at + n - 1 > 16:
            if d.fault == "store_refused" and at < 16:
                note[at:16] = data[1:17 - at]
            return 3, [3]
        old = 0 if d.fault == "old_byte_zero" else note[at]
        note[at:at + n - 1] = data[1:]
        return 0, [old]
    if kind == 4 and n == 2:
        at, size = data
        if size < 1 or size > 8 or at + size > 16:
            return 3, [3]
        return 0, note[at:at + size]
    if kind == 5 and n == 0:
        return 0, word(txn["position"])
    return 1, [1]


def reply(d, seen, body, pq):
    p, q = mix(pq, body)
    if d.fault == "bad_check":
        q ^= 0x10
    shifts = (6, 4, 2, 0) if d.fault == "digit_order" else (0, 2, 4, 6)

    def code(data):
        return [DIGIT[b >> s & 3] for b in data for s in shifts]

    symbols = [OPEN] + code(body[:2]) + [JOIN] + code(body[2:]) + [JOIN] + code((p, q)) + [CLOSE]
    wait = 200 if d.fault == "late_reply" else d.span(44, 95, 146)
    t = seen - 3 + wait - 1             # wires are seen 3 ticks late, and a change shows one tick after drive()
    for i, m in enumerate(symbols):
        if i:
            t += 90 if d.fault == "slow_symbols" else d.span(50, 60, 75)
        plan = []
        for j in range(3):
            if m >> j & 1:
                skew = 20 if d.fault == "skewed_wires" else d.span(0, 0, 4)
                plan.append((skew if plan else 0, j))
        for off, j in sorted(plan):
            yield from d.until(t + off)
            d.mem["say"] ^= 1 << j
            d.drive(SAY[j], d.mem["say"] >> j & 1)


def transact(d, txn, k):
    if d.fault == "skip_last" and k == LAST:
        yield from d.sleep(100)
        return None
    damaged = foreign = 0
    fresh = True
    d.drive("RDY", 1)
    while True:
        symbols, seen = yield from receive(d, fresh)
        fresh = False
        got = parse(symbols)
        if got is None:
            damaged += 1
            continue
        body, chk = got
        head, kind, tag, data = body[0] & 15, body[0] >> 4, body[1] & 15, body[2:]
        pq = mix((0x5A, 0xC3), body)
        if pq != chk and d.fault != "answer_damaged":
            damaged += 1
            if d.fault == "store_damaged" and head == txn["head"] and kind == 3:
                act(d, txn, kind, data)
            continue
        if head != 15 and head != txn["head"] and d.fault != "answer_foreign":
            foreign += 1
            continue
        break
    refused, payload = act(d, txn, kind, data)
    if head != 15 or d.fault == "answer_all" or d.fault == "answer_refused_all" and refused:
        out = 14 if refused else kind
        yield from reply(d, seen, [out << 4 | txn["head"], len(payload) << 4 | tag] + payload, pq)
    yield from d.sleep(10)
    d.drive("RDY", 0)
    if d.fault == "wrong_return":
        foreign = 0
    if d.fault == "refused_all_unreported" and head == 15:
        refused = 0
    return {"kind": kind, "tag": tag, "to_all": int(head == 15), "data": data,
            "refused": refused, "damaged": damaged, "foreign": foreign}
