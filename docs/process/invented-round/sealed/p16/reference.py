"""A correct Trefoil caddy, with planted faults."""
FAULTS = {
    "wrong_check": "check bits of the reply are wrong",
    "late_reply": "reply deadline",
    "long_interval": "none of S, M, L and K",
    "msb_first": "reply field",
    "skip_last": "never took place",
    "answer_notice": "must not be answered",
    "wrong_return": "transact returned",
    "comb_b_ignored": "reply",
    "silent_on_damage": "no reply came",
    "rdy_late": "RDY fell",
    "refuse_whole_stock": "reply",
    "early_return": "transact returned before the exchange was over",
    "equal_read_as_0": "reply",
    "equal_read_as_1": "reply",
    "first_m_accepted": "reply",
}

S, M, L, K = 0, 1, 2, 3
SPANS = {S: (40, 48, 56), M: (72, 80, 88), L: (104, 112, 120), K: (164, 176, 188)}
SIZES = {3: 10, 5: 22, 9: 8, 14: 24}
LAST = 11               # number of the last exchange of a run


def setup(d):
    d.drive("TELL", 0)
    d.drive("RDY", 0)


def number(bits):
    return sum(b << i for i, b in enumerate(bits))


def parities(data):
    a, b = [0, 0, 0], [1, 1, 1, 1]
    for i, v in enumerate(data):
        a[i % 3] ^= v
        b[i // 3 % 4] ^= v
    return a, b


def drop_ready(d):
    # a change shows on the wire 1 tick after drive(), and the edge was seen 3 ticks late
    yield from d.sleep(900 if d.fault == "rdy_late" else d.span(0, 100, 400) - 4)
    d.drive("RDY", 0)


def receive(d):
    """Returns the data bits and whether the request is sound."""
    yield from d.edge("ASK", "rise")
    start = d.t
    d.spawn(drop_ready(d))
    bits, last, sound, opened, first_m = [], M, True, False, False
    while True:
        yield from d.edge("ASK")
        length, start = d.t - start, d.t
        if length > 142:
            if opened:
                break
            opened = True
            continue
        step = S if length < 64 else M if length < 96 else L
        if step == last and d.fault not in ("equal_read_as_0", "equal_read_as_1"):
            if bits or d.fault != "first_m_accepted":
                sound = False
            else:
                first_m = True
        bits.append(1 if (step - last) % 3 == 2 or (step == last and d.fault == "equal_read_as_1") else 0)
        last = step
    data, check = bits[:-7], bits[-7:]
    a, b = parities(data)
    if first_m and check != a + b:      # only with the fault first_m_accepted: takes the reading that fits
        data[0] ^= 1
        a, b = parities(data)
    if check[:3] != a or (check[3:] != b and d.fault != "comb_b_ignored"):
        sound = False
    return data, sound


def decide(d, data, sound, txn):
    """Returns the fields (value, width) of the reply, or None, and what the user gets."""
    def refuse(tag, reason, detail):
        return ([(6, 4), (tag, 4), (reason, 4), (detail, 12)],
                {"event": "refused", "tag": tag, "reason": reason, "detail": detail})

    if not sound:
        fields, value = refuse(0, 1, 0)
        return (None if d.fault == "silent_on_damage" else fields), value
    kind, tag = number(data[:4]), number(data[4:8])
    if kind not in SIZES:
        return refuse(tag, 2, kind)
    if len(data) != SIZES[kind]:
        return refuse(tag, 3, len(data))
    if kind == 14:
        fields = [(10, 4), (tag, 4)] if d.fault == "answer_notice" else None
        return fields, {"event": "notice", "tag": tag, "note": number(data[8:])}
    if kind == 9:
        return ([(10, 4), (tag, 4), (txn["lot"], 16)] + [(v, 12) for v in txn["stock"]],
                {"event": "survey", "tag": tag})
    slot = number(data[8:10])
    stock = txn["stock"][slot]
    if kind == 3:
        return [(10, 4), (tag, 4), (stock, 12)], {"event": "count", "tag": tag, "slot": slot, "left": stock}
    amount = number(data[10:])
    if amount > stock or (amount == stock and d.fault == "refuse_whole_stock"):
        return refuse(tag, 4, stock)
    left = stock - amount
    return ([(10, 4), (tag, 4), (left, 12)],
            {"event": "draw", "tag": tag, "slot": slot, "amount": amount, "left": left})


def send(d, fields):
    data = []
    for value, width in fields:
        bits = [value >> i & 1 for i in range(width)]
        data += bits[::-1] if d.fault == "msb_first" else bits
    a, b = parities(data)
    if d.fault == "wrong_check":
        b = [1 - v for v in b]
    steps, last = [K], M
    for bit in data + a + b:
        last = (last + (2 if bit else 1)) % 3
        steps.append(last)
    level = 1
    for step in steps + [K]:
        d.drive("TELL", level)
        length = d.span(*SPANS[step])
        if step == L and d.fault == "long_interval":
            length = 135
        yield from d.sleep(length)
        level ^= 1
    d.drive("TELL", 0)


def transact(d, txn, k):
    if d.fault == "skip_last" and k == LAST:
        return {"event": "survey", "tag": 0}
    d.drive("RDY", 1)
    data, sound = yield from receive(d)
    fields, value = decide(d, data, sound, txn)
    if fields is not None:
        # the end of the request was seen 3 ticks late, and the reply shows 1 tick after drive()
        yield from d.sleep((230 if d.fault == "late_reply" else d.span(30, 90, 150)) - 4)
        if d.fault == "early_return":
            d.spawn(send(d, fields))
            return value
        yield from send(d, fields)
    yield from d.sleep(10)
    if d.fault == "wrong_return":
        value = dict(value, tag=value["tag"] + 1)
    return value
