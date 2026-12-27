"""Reference head for SLUICE, with planted faults."""

FAULTS = {
    "bad_check": "check bits",
    "late_reply": "BACK did not rise",
    "short_clock": "was high for",
    "lsb_first": "payload",
    "skip_last": "did not take place",
    "answer_hush": "must not be answered",
    "stale_return": "transact returned gates",
    "silent_on_damage": "BACK did not rise",
    "ignore_locks": "code",
    "unsigned_step": "code",
    "say_on_rise": "SAY changed",
    "slow_ready": "RDY fell",
}

SEEN = 3        # the device sees an edge this many ticks after it happened
LAST = 11       # number of the last exchange, for the fault "skip_last"


def setup(d):
    for name in ("RDY", "TICK", "BACK", "SAY"):
        d.drive(name, 0)
    d.mem["gates"] = [0, 0, 0, 0]


def to_bits(value, n):
    return [int(c) for c in format(value, "0%db" % n)]


def to_int(bits):
    return int("".join(map(str, bits)), 2)


def parities(body, a_odd, b_odd):
    a = [(sum(body[j::5]) + a_odd) % 2 for j in range(5)]
    b = [(sum(body[j::7]) + b_odd) % 2 for j in range(7)]
    return a + b


def decide(d, bits, txn):
    """Returns (code, payload as a list of (value, width), kind, tag, hush) and carries the request out."""
    gates, locks, n = d.mem["gates"], txn["locks"], len(bits)
    if n < 22 or parities(bits[:-12], 1, 0) != bits[-12:]:
        return 1, [(n, 8)], None, None, None
    kind, hush, gate, tag = to_int(bits[0:3]), bits[3], to_int(bits[4:6]), to_int(bits[6:10])
    load = bits[10:-12]
    head = (kind, tag, hush)
    if d.fault == "ignore_locks":
        locks_checked = 0
    else:
        locks_checked = locks

    if kind == 1:                                       # LOOK
        if load:
            return (3, [(n, 8)]) + head
        return (0, [(gates[gate], 8), (txn["flow"], 12)]) + head

    if kind == 2:                                       # NUDGE
        if len(load) != 8:
            return (3, [(n, 8)]) + head
        raw = to_int(load)
        step = raw - 256 if raw >= 128 and d.fault != "unsigned_step" else raw
        before = gates[gate]
        after = before + step
        if after < 0 or after > 100:
            return (4, [(raw, 8)]) + head
        if locks_checked & (1 << gate):
            return (5, [(locks, 8)]) + head
        gates[gate] = after
        return (0, [(before, 8), (after, 8)]) + head

    before = list(gates)
    if kind == 4:                                       # FAN
        if len(load) < 4 or len(load) != 4 + 8 * sum(load[:4]):
            return (3, [(n, 8)]) + head
        mask = to_int(load[:4])
        if mask == 0:
            return (4, [(0, 8)]) + head
        new, at = {}, 4
        for g in range(4):
            if mask & (1 << g):
                new[g] = to_int(load[at:at + 8])
                at += 8
        too_big = [v for v in new.values() if v > 100]
        if too_big:
            return (4, [(too_big[0], 8)]) + head
        if mask & locks_checked:
            return (5, [(locks, 8)]) + head
        for g, v in new.items():
            gates[g] = v
    elif kind == 7:                                     # SHUT
        if load:
            return (3, [(n, 8)]) + head
        for g in range(4):
            if not locks & (1 << g):
                gates[g] = 0
    else:
        return (2, [(kind, 8)]) + head
    changed = sum(1 << g for g in range(4) if gates[g] != before[g])
    return (0, [(changed, 4), (sum(gates), 12)]) + head


def drop_ready(d, tick):
    yield from d.until(tick)
    d.drive("RDY", 0)


def high_time(d):
    return 20 if d.fault == "short_clock" else d.span(30, 40, 60)


def receive(d):
    """Clocks the request in. Returns its bits and the tick at which CALL fell."""
    bits = []
    while True:
        d.drive("TICK", 1)
        start, high = d.t, high_time(d)
        fell = yield from d.wait("CALL", 0, high)
        yield from d.until(start + high)
        bit = d.level("ASK")
        d.drive("TICK", 0)
        if fell is not None:
            return bits, fell - SEEN
        bits.append(bit)
        yield from d.sleep(d.span(30, 40, 60))


def send(d, bits):
    d.drive("BACK", 1)
    d.drive("SAY", bits[0])
    yield from d.sleep(d.span(30, 40, 60))
    for i, bit in enumerate(bits):
        d.drive("SAY", bit)                             # with "say_on_rise" this is the moment of the change
        d.drive("TICK", 1)
        yield from d.sleep(high_time(d))
        d.drive("TICK", 0)
        if i + 1 < len(bits):
            if d.fault != "say_on_rise":
                d.drive("SAY", bits[i + 1])
            yield from d.sleep(d.span(30, 40, 60))
    yield from d.sleep(d.span(20, 40, 60))
    d.drive("BACK", 0)
    d.drive("SAY", 0)


def transact(d, txn, k):
    old = list(d.mem["gates"])
    if d.fault == "skip_last" and k == LAST:
        return {"code": 0, "bits": 0, "kind": 0, "tag": 0, "hush": 0, "gates": old}
    d.drive("RDY", 1)
    call = (yield from d.wait("CALL", 1)) - SEEN
    # a level that is driven at tick t is on the wire at t + 1
    d.spawn(drop_ready(d, call + (500 if d.fault == "slow_ready" else d.span(5, 100, 300)) - 1))
    yield from d.until(call + d.span(40, 80, 150) - 1)
    bits, fell = yield from receive(d)

    code, payload, kind, tag, hush = decide(d, bits, txn)
    answer = not hush or d.fault == "answer_hush"
    if code == 1 and d.fault == "silent_on_damage":
        answer = False
    if answer:
        body = to_bits(code, 3) + to_bits(tag or 0, 4)
        for value, width in payload:
            part = to_bits(value, width)
            body += part[::-1] if d.fault == "lsb_first" else part
        check = parities(body, 0, 1)
        if d.fault == "bad_check":
            check[0] ^= 1
        wait = 300 if d.fault == "late_reply" else d.span(60, 110, 150)
        yield from d.until(fell + wait - 1)
        yield from send(d, body + check)
    yield from d.sleep(10)
    gates = old if d.fault == "stale_return" else list(d.mem["gates"])
    return {"code": code, "bits": len(bits), "kind": kind, "tag": tag, "hush": hush, "gates": gates}
