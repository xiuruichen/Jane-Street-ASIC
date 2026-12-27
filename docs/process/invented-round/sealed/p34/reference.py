"""A correct Quintflip probe, with planted faults."""

FAULTS = {
    "bad_check": "check field",
    "bit_order": "carries",
    "byte_order": "body",
    "sequence_wrap": "urgent and sequence",
    "slow_symbols": "after the previous symbol",
    "short_opening": "opening hold",
    "long_closing": "closing hold",
    "skewed_wire": "apart",
    "no_return": "did not return to rest",
    "sent_twice": "more was sent",
    "last_missing": "nothing was sent",
    "wrong_return": "transact returned",
}

LINES = ("L0", "L1", "L2", "L3", "L4")
# Wires that flip for each nibble, bit b for wire Lb.
FLIPS = (0b11111, 0b11110, 0b11101, 0b11100, 0b11011, 0b11010, 0b11001, 0b00111,
         0b10111, 0b10110, 0b10101, 0b01011, 0b10011, 0b01101, 0b01110, 0b01111)
LAST = 9            # number of the last exchange, only for the fault "last_missing"


def setup(d):
    for n in LINES:
        d.drive(n, 0)
    d.mem["seq"] = 0
    d.mem["state"] = 0


def check_of(nibbles):
    reg = 0x6C3
    for n in nibbles:
        reg ^= n << 8
        for _ in range(4):
            reg = (reg << 1) ^ (0x19A5 if reg & 0x800 else 0)
    return reg


def build(d, txn, seq):
    order = "little" if d.fault == "byte_order" else "big"

    def number(v, size):
        return (v & (1 << 8 * size) - 1).to_bytes(size, order)

    kind = txn["type"]
    if kind == "alive":
        code, body = 0, number(txn["uptime"], 2)
    elif kind == "event":
        code, body = 3, bytes([txn["code"]]) + number(txn["time"], 3)
    else:
        body = bytes([txn["channel"] << 4 | txn["scale"] & 15])
        if kind == "reading":
            code, body = 1, body + number(txn["value"], 2)
        else:
            code, body = 2, body + bytes([txn["interval"]]) + b"".join(number(s, 2) for s in txn["samples"])
    nibbles = [code, txn["urgent"] << 3 | seq, txn["probe"], len(body)]
    for b in body:
        nibbles += [b >> 4, b & 15]
    check = check_of(nibbles)
    if d.fault == "bad_check":
        check ^= 1
    return nibbles + [check >> 8, check >> 4 & 15, check & 15], check


def flip(d, wires):
    d.mem["state"] ^= wires
    late = d.fault == "skewed_wire" and wires & 0x10
    for i, n in enumerate(LINES):
        if not (late and i == 4):
            d.drive(n, d.mem["state"] >> i & 1)
    if late:
        yield from d.sleep(16)
        d.drive("L4", d.mem["state"] >> 4 & 1)


def send(d, nibbles):
    t = d.t
    yield from flip(d, 0x1F)
    t += 120 if d.fault == "short_opening" else d.span(160, 180, 200)
    for i, n in enumerate(nibbles):
        if i:
            t += 80 if d.fault == "slow_symbols" else d.span(50, 60, 70)
        yield from d.until(t)
        if d.fault == "bit_order":
            n = int(format(n, "04b")[::-1], 2)
        yield from flip(d, FLIPS[n])
    t += 260 if d.fault == "long_closing" else d.span(150, 180, 210)
    yield from d.until(t)
    if d.mem["state"] and d.fault != "no_return":
        yield from flip(d, d.mem["state"])
    yield from d.sleep(d.span(600, 700, 900))


def transact(d, txn, k):
    seq = d.mem["seq"]
    if seq < 7:
        d.mem["seq"] = seq + 1
    else:
        d.mem["seq"] = 0 if d.fault == "sequence_wrap" else 1
    nibbles, check = build(d, txn, seq)
    yield from d.sleep(d.span(20, 200, 2000))
    if not (d.fault == "last_missing" and k == LAST):
        yield from send(d, nibbles)
        if d.fault == "sent_twice":
            yield from send(d, nibbles)
    if d.fault == "wrong_return":
        seq += 1
    return {"seq": seq, "check": check}
