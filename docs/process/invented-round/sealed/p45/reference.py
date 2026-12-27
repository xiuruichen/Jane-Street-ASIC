"""A correct PLAIT device, with planted faults."""

FAULTS = {
    "check_not_inverted": "check bits",         # q0..q4 without the inversion
    "late_copy": "copy 2",                      # copy 2 of an alarm opens too late
    "long_too_long": "neither SHORT",           # LONG outside its tolerance
    "close_early": "closing edge",              # wires fall too soon after the last symbol
    "lsb_first": "field",                       # fields sent least significant bit first
    "raw_samples": "field burst byte",          # samples instead of differences
    "last_left_out": "no frame",                # the last exchange is not sent
    "copy_not_exchanged": "must open",          # copy 2 has the lead wire of copy 1
    "copy_missing": "copy 2",                   # a serious alarm is sent only once
    "copy_unwanted": "extra edge",              # a mild alarm is sent twice
    "copy_counts": "field seq",                 # copy 2 has the next sequence number
    "seq_no_wrap": "field seq",                 # 7 is followed by 1
    "wrong_return": "returned",                 # the returned check has its lowest bit wrong
}

EXCHANGES = 10
OTHER = {"PLA": "PLB", "PLB": "PLA"}


def setup(d):
    d.drive("PLA", 0)
    d.drive("PLB", 0)
    d.mem["seq"] = 0


def body_of(d, txn, seq):
    bits = []

    def put(value, width):
        new = [(value >> i) & 1 for i in range(width)]
        bits.extend(new if d.fault == "lsb_first" else new[::-1])

    kind = txn["type"]
    put(("reading", "burst", "alarm", "beat").index(kind), 2)
    put(seq, 3)
    put(txn["station"], 5)
    if kind == "reading":
        put(txn["channel"], 4)
        put(txn["value"] & 0xFFF, 12)
    elif kind == "burst":
        put(txn["channel"], 3)
        put(len(txn["samples"]) - 1, 3)
        last = 0
        for s in txn["samples"]:
            put((s - last) & 0xFF, 8)
            if d.fault != "raw_samples":
                last = s
    elif kind == "alarm":
        put(txn["code"], 6)
        put(txn["severity"], 2)
    else:
        put(txn["uptime"], 16)
        put(txn["supply"], 8)
    return bits


def check_of(d, body):
    p, q = [0] * 7, [0 if d.fault == "check_not_inverted" else 1] * 5
    for i, b in enumerate(body):
        p[i % 7] ^= b
        q[i % 5] ^= b
    return [p[0], q[0], p[1], q[1], p[2], q[2], p[3], q[3], p[4], q[4], p[5], p[6]]


def send(d, lead, bits, t):
    """Sends one frame that opens at tick t. Returns the tick of its last symbol edge."""
    level = {"PLA": 0, "PLB": 0}

    def flip(wire):
        level[wire] ^= 1
        d.drive(wire, level[wire])

    yield from d.until(t)
    flip(lead)
    t += d.span(150, 160, 170)
    yield from d.until(t)
    wire = OTHER[lead]
    flip(wire)
    for x, y in zip(bits[::2], bits[1::2]):
        if y:
            t += 124 if d.fault == "long_too_long" else d.span(90, 100, 110)
        else:
            t += d.span(52, 60, 68)
        yield from d.until(t)
        if x:
            wire = OTHER[wire]
        flip(wire)
    yield from d.until(t + (120 if d.fault == "close_early" else d.span(150, 160, 170)))
    for n in ("PLA", "PLB"):
        if level[n]:
            flip(n)
    return t


def transact(d, txn, k):
    seq = d.mem["seq"]
    d.mem["seq"] = (seq + 1) % 8
    if d.fault == "seq_no_wrap" and seq == 7:
        d.mem["seq"] = 1
    body = body_of(d, txn, seq)
    check = check_of(d, body)
    value = int("".join(map(str, check)), 2)
    if d.fault == "wrong_return":
        value ^= 1
    reply = {"seq": seq, "check": value}
    if d.fault == "last_left_out" and k == EXCHANGES - 1:
        return reply

    last = yield from send(d, "PLA", body + check, d.t + d.span(20, 400, 2000))
    twice = txn["type"] == "alarm" and txn["severity"] >= 2
    if d.fault == "copy_missing":
        twice = False
    if d.fault == "copy_unwanted" and txn["type"] == "alarm":
        twice = True
    if twice:
        if d.fault == "copy_counts":
            body = body_of(d, txn, (seq + 1) % 8)
            check = check_of(d, body)
        lead = "PLA" if d.fault == "copy_not_exchanged" else "PLB"
        gap = 720 if d.fault == "late_copy" else d.span(560, 600, 640)
        last = yield from send(d, lead, body + check, last + gap)
    yield from d.until(last + 600)
    return reply
