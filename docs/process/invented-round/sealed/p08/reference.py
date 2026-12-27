"""PARLEY: a correct station, with planted faults."""

FAULTS = {
    "ask_check": "the check of ASK",
    "verdict_unchained": "the check of VERDICT",
    "late_verdict": "deadline",
    "long_interval": "neither S nor M nor L",
    "ceiling_bit_order": "ceiling",
    "last_left_out": "no ASK",
    "answers_content": "after CONTENT",
    "heat_unsigned": "returned",
    "turn_counts_content": "turn",
    "equal_deferred": "result",
    "gate_on_defer": "GATE changes after a VERDICT that defers",
    "gate_ignores_soft": "the pulse on GATE",
    "late_release": "does not release LINE",
    "returns_early": "transact returned before the exchange had ended",
}

LENGTHS = (60, 100, 140)
LAST = 8                                      # number of the last exchange, only for the fault "last_left_out"


def to_bits(value, n):
    return [(value >> i) & 1 for i in range(n)]


def to_int(bits):
    return sum(b << i for i, b in enumerate(bits))


def check_of(bits, r):
    for b in bits:
        x = (r ^ b) & 1
        r >>= 1
        if x:
            r ^= 0xCD
    return r


def setup(d):
    d.drive("GATE", 0)
    d.mem["turn"] = 13


def say(d, bits):
    """Sends a message at once. Returns the tick at which the last edge was made."""
    d.drive("LINE", 1)
    yield from d.sleep(d.span(220, 240, 260))
    prev, level = 2, 0
    for b in bits:
        prev = (prev + (2 if b else 1)) % 3
        d.drive("LINE", level)
        level ^= 1
        n = LENGTHS[prev]
        if d.fault == "long_interval" and prev == 2:
            yield from d.sleep(170)
        else:
            yield from d.sleep(d.span(n - 12, n, n + 12))
    d.drive("LINE", 0)
    last = d.t
    yield from d.sleep(100 if d.fault == "late_release" else d.span(20, 40, 60))
    d.release("LINE")
    return last


def hear(d):
    """Receives WANT or CONTENT. Returns its bits and the tick at which the last edge was seen."""
    yield from d.edge("LINE", "rise")
    last = yield from d.edge("LINE", "fall")
    prev, bits, count = 2, [], 18
    while len(bits) < count:
        t = yield from d.edge("LINE", "any")
        size = 0 if t - last < 80 else 1 if t - last < 120 else 2
        bits.append(0 if size == (prev + 1) % 3 else 1)
        prev, last = size, t
        if len(bits) == 2 and to_int(bits) == 1:
            count = 30
    return bits, last


def pulse_gate(d, start, width):
    yield from d.until(start)
    d.drive("GATE", 1)
    yield from d.sleep(width)
    d.drive("GATE", 0)


def transact(d, txn, k):
    if d.fault == "last_left_out" and k == LAST:
        return {"outcome": "content", "heat": 0}
    ceiling = txn["ceiling"]
    sent = to_bits(ceiling, 8)
    if d.fault == "ceiling_bit_order":
        sent.reverse()
    body = to_bits(0, 2) + to_bits(txn["slot"], 4) + sent + to_bits(d.mem["turn"], 4)
    chk = check_of(body, 0x5C)
    if d.fault == "ask_check":
        chk ^= 0x10
    yield from say(d, body + to_bits(chk, 8))

    bits, seen = yield from hear(d)
    chain = to_int(bits[-8:])
    # an edge is seen 3 ticks late, and a level that is set now is on the wire 1 tick later
    start = seen - 4 + (700 if d.fault == "late_verdict" else d.span(150, 300, 480))

    if to_int(bits[:2]) == 2:
        heat = to_int(bits[2:10])
        if heat > 127 and d.fault != "heat_unsigned":
            heat -= 256
        if d.fault == "turn_counts_content":
            d.mem["turn"] = (d.mem["turn"] + 1) % 16
        if d.fault == "answers_content":
            yield from d.until(start)
            body = to_bits(3, 2) + to_bits(0, 2) + to_bits(0, 8)
            yield from say(d, body + to_bits(check_of(body, chain), 8))
        yield from d.sleep(300)
        return {"outcome": "content", "heat": heat}

    most, least, soft = to_int(bits[2:10]), to_int(bits[10:18]), to_int(bits[18:22])
    if most <= ceiling:
        result, amount, outcome = 0, most, "full"
    elif least < ceiling or (least == ceiling and d.fault != "equal_deferred"):
        result, amount, outcome = 1, ceiling, "trimmed"
    else:
        result, amount, outcome = 2, least - ceiling, "deferred"
    body = to_bits(3, 2) + to_bits(result, 2) + to_bits(amount, 8)
    chk = check_of(body, 0x5C if d.fault == "verdict_unchained" else chain)
    yield from d.until(start)
    last = yield from say(d, body + to_bits(chk, 8))
    d.mem["turn"] = (d.mem["turn"] + 1) % 16

    if result != 2 or d.fault == "gate_on_defer":
        pulse = 240 if d.fault == "gate_ignores_soft" else 240 + 40 * soft
        width = d.span(pulse - 20, pulse, pulse + 20)
        if d.fault == "returns_early":
            d.spawn(pulse_gate(d, last + 200, width))
            return {"outcome": outcome, "most": most, "least": least, "soft": soft, "amount": amount}
        yield from pulse_gate(d, last + d.span(200, 300, 400), width)
    yield from d.sleep(300)
    return {"outcome": outcome, "most": most, "least": least, "soft": soft, "amount": amount}
