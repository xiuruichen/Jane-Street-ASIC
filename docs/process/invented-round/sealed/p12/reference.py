"""A correct TAPSTER tap head (see sheet.md), with planted faults."""

FAULTS = {
    "bad_check": "check byte",              # the check byte of every reply is wrong
    "unchained_check": "check byte",        # replies start the check from 0x5A, not from the request's check byte
    "late_reply": "no reply within",        # the lift comes after the deadline
    "silent_garbled": "no reply within",    # damaged requests are not answered
    "slow_bits": "later than 30 ticks",     # reply bits change too late after the clock
    "late_release": "did not release LINE", # LINE is held too long at the closing pulse
    "bit_order": "of the reply is 0x",      # most significant bit first (a head such as 0x99 reads the same both ways)
    "byte_order": "data byte",              # numbers with the low byte first
    "plain_guard": "guard bit",             # guard without the byte number
    "guard_first": "data byte",             # guards are looked at before the number of cells
    "answers_chalk": "must not be answered",
    "skips_last": "did not take place",     # the last exchange is left out
    "ready_late_low": "RDY fell later",
    "wrong_receipt": "for receipt",         # the return value has the wrong receipt
}

LAST = 11                                   # number of the last exchange of a run


def setup(d):
    d.drive("RDY", 0)
    d.release("LINE")


def crc(data, r):
    for byte in data:
        r ^= byte
        for _ in range(8):
            r = (r >> 1) ^ (0xC6 if r & 1 else 0)
    return r


def high_first(v, n):
    return list(v.to_bytes(n, "big"))


def busy(d):
    yield from d.sleep(600 if d.fault == "ready_late_low" else d.span(2, 100, 390))
    d.drive("RDY", 0)


def receive(d):
    """The cells of the request, and the tick at which the closing pulse was seen to fall."""
    cells = []
    while True:
        rise = yield from d.edge("CK", "rise")
        if not cells:
            d.spawn(busy(d))
        bit = d.level("LINE")
        fall = yield from d.edge("CK", "fall")
        if fall - rise > 88:
            return cells, fall
        cells.append(bit)


def decide(d, cells, txn):
    """(code, ticket, data, start of the check, event, fields); code is None if there is no reply."""
    if len(cells) % 9 and d.fault != "guard_first":
        return 0xF, None, [1], 0xA6, "garbled", [1]
    data, guards_fit = [], True
    for i in range(len(cells) // 9):
        byte = parity = 0
        for j in range(8):
            byte |= cells[9 * i + j] << j
            parity ^= cells[9 * i + j]
        guards_fit = guards_fit and cells[9 * i + 8] == parity ^ (i & 1)
        data.append(byte)
    if not guards_fit:
        return 0xF, None, [2], 0xA6, "garbled", [2]
    if crc(data, 0x5A) != 0:                # running over the check byte as well leaves zero
        return 0xF, None, [3], 0xA6, "garbled", [3]

    kind, ticket, args, start = data[0] >> 4, data[0] & 15, data[1:-1], data[-1]

    def refused(reason):
        return 0xE, ticket, [reason], start, "refused", [kind, reason]

    def number(v, n):
        b = high_first(v, n)
        return b[::-1] if d.fault == "byte_order" else b

    sizes = {1: 1, 2: 3, 4: 1, 7: 2}
    if kind not in sizes:
        return refused(1)
    if len(args) != sizes[kind]:
        return refused(2)
    if kind == 7:
        return None, ticket, [], start, "chalk", [args[0] * 256 + args[1]]
    if kind == 4:
        if args[0] == 0 or args[0] > 15:
            return refused(3)
        total = sum(txn["stock"][n] for n in range(4) if args[0] & (1 << n))
        return 0xB, ticket, number(total, 3), start, "tally", [args[0]]
    tap = args[0]
    if tap > 3:
        return refused(3)
    stock = txn["stock"][tap]
    if kind == 1:
        return 0x9, ticket, number(stock, 2) + [txn["warmth"]], start, "look", [tap]
    amount = args[1] * 256 + args[2]
    if amount == 0:
        return refused(3)
    if txn["barred"] & (1 << tap):
        return refused(4)
    if amount > stock:
        return refused(5)
    return 0xA, ticket, number(stock - amount, 2), start, "pour", [tap, amount]


def encode(d, code, ticket, data, start):
    msg = [code << 4 | (ticket or 0)] + data
    if d.fault == "unchained_check" and code != 0xF:
        start = 0x5A
    c = crc(msg, start)
    msg.append(c ^ 1 if d.fault == "bad_check" else c)
    cells = []
    for i, byte in enumerate(msg):
        bits = [(byte >> j) & 1 for j in range(8)]
        guard = sum(bits) & 1
        if d.fault != "plain_guard":
            guard ^= i & 1
        if d.fault == "bit_order":
            bits.reverse()
        cells += bits + [guard]
    return cells


def transact(d, txn, k):
    if d.fault == "skips_last" and k == LAST:
        return None
    yield from d.sleep(d.span(800, 1500, 4000))         # the values are loaded
    d.drive("RDY", 1)
    cells, closed = yield from receive(d)
    code, ticket, data, start, event, fields = decide(d, cells, txn)
    result = {"event": event, "ticket": ticket, "fields": fields, "receipt": None}

    if code is None:
        if d.fault == "answers_chalk":
            yield from d.until(closed + 100)
            d.drive("LINE", 1)
            yield from d.sleep(100)
            d.release("LINE")
        return result
    if d.fault == "silent_garbled" and code == 0xF:
        return result

    out = encode(d, code, ticket, data, start)
    yield from d.until(closed + (560 if d.fault == "late_reply" else d.span(40, 200, 470)))
    d.drive("LINE", 1)
    for bit in out:
        yield from d.edge("CK", "rise")
        yield from d.sleep(38 if d.fault == "slow_bits" else d.span(2, 6, 22))
        d.drive("LINE", bit)
    yield from d.edge("CK", "rise")
    yield from d.sleep(46 if d.fault == "late_release" else d.span(2, 6, 22))
    d.release("LINE")
    yield from d.edge("CK", "fall")
    result["receipt"] = d.level("LINE")
    if d.fault == "wrong_receipt":
        result["receipt"] ^= 1
    return result
