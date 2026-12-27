"""A correct TURNSTILE pod, with planted faults."""

POLY, START = 0x4B7, 0x9D2
EVERYONE = 15
GAUGE, DOSE, HOLD, FREE = 0x3, 0x5, 0xA, 0xC
LEVEL, GRANT, DENY = 0x6, 0x9, 0xE
BODY = {GAUGE: 0, DOSE: 24, HOLD: 8, FREE: 0}
C, OPEN = 2, 3
PULLS = {0: (0, 1), 1: (1, 0), 2: (0, 0), 3: (1, 1)}
SYMBOL = {v: k for k, v in PULLS.items()}

FAULTS = {
    "wrong_check": "check value",
    "unchained_check": "check value",
    "late_reply": "deadline",
    "slow_took": "TOOK rose",
    "unsettled": "settled",
    "stock_msb_first": "field",
    "turns_reversed": "kind",
    "last_left_out": "never took place",
    "answers_foreign": "silent",
    "answers_everyone": "silent",
    "accepts_repeat": "silent",
    "hold_forgotten": "field cause",
    "held_checked_last": "field cause",
    "gauge_refused_while_held": "kind",
    "ready_stuck": "RDY",
    "wrong_return": "transact returned",
}


def lsb_first(value, width):
    return [(value >> i) & 1 for i in range(width)]


def number(bits):
    return sum(b << i for i, b in enumerate(bits))


def check_value(bits, reg):
    for b in bits:
        turn = (reg >> 11) ^ b
        reg = (reg << 1) & 0xFFF
        if turn:
            reg ^= POLY
    return reg


def setup(d):
    d.drive("TOOK", 0)
    d.drive("RDY", 0)
    d.release("DA")
    d.release("DB")
    d.mem["held"] = False


def put(d, symbol):
    for name, level in zip(("DA", "DB"), PULLS[symbol]):
        if level:
            d.release(name)
        else:
            d.drive(name, 0)


def drop_ready(d):
    yield from d.sleep(d.span(10, 100, 300))
    d.drive("RDY", 0)


def decide(d, txn, bits, bad):
    """Returns (reply bits without check or None, value of the request's check, result for the user)."""
    if bad or len(bits) < 20:
        return None, 0, {"event": "damaged"}
    body, check = bits[:-12], check_value(bits[:-12], START)
    if [(check >> i) & 1 for i in range(11, -1, -1)] != bits[-12:]:
        return None, 0, {"event": "damaged"}
    pod, verb, rest = number(body[:4]), number(body[4:8]), body[8:]
    if BODY.get(verb) != len(rest):
        return None, 0, {"event": "damaged"}
    if pod not in (txn["pod"], EVERYONE) and d.fault != "answers_foreign":
        return None, 0, {"event": "foreign"}
    if verb == HOLD:
        d.mem["held"] = d.fault != "hold_forgotten"
        reply = lsb_first(GRANT, 4) + lsb_first(0, 16) if d.fault == "answers_everyone" else None
        return reply, check, {"event": "hold", "reason": number(rest)}
    if verb == FREE:
        d.mem["held"] = False
        return None, 0, {"event": "free"}
    if verb == GAUGE:
        if d.fault == "gauge_refused_while_held" and d.mem["held"]:
            return lsb_first(DENY, 4) + lsb_first(1, 4), check, {"event": "gauge"}
        stock = lsb_first(txn["stock"], 16)
        if d.fault == "stock_msb_first":
            stock.reverse()
        return lsb_first(LEVEL, 4) + stock + lsb_first(txn["temp"] & 0xFF, 8), check, {"event": "gauge"}
    volume, speed = number(rest[:16]), number(rest[16:])
    cause = 1 if d.mem["held"] else 2 if speed > txn["top_speed"] else 3 if volume > txn["stock"] else 0
    if d.fault == "held_checked_last":
        cause = 2 if speed > txn["top_speed"] else 3 if volume > txn["stock"] else 1 if d.mem["held"] else 0
    back = {"event": "deny", "cause": cause, "volume": volume, "speed": speed}
    if cause:
        return lsb_first(DENY, 4) + lsb_first(cause, 4), check, back
    del back["cause"]
    back["event"] = "grant"
    if d.fault == "wrong_return":
        back["volume"] = txn["stock"] - volume + 70000
    return lsb_first(GRANT, 4) + lsb_first(txn["stock"] - volume, 16), check, back


def transact(d, txn, k):
    if d.fault == "last_left_out" and k == 11:
        return None
    d.drive("RDY", 1)
    while d.level("DA") or d.level("DB"):
        yield from d.change(("DA", "DB"))
    if d.fault != "ready_stuck":
        d.spawn(drop_ready(d))

    # the request
    bits, last, bad = [], C, False
    while True:
        yield from d.wait("STEP", 1)
        symbol = SYMBOL[(d.level("DA"), d.level("DB"))]
        yield from d.sleep(170 if d.fault == "slow_took" else d.span(2, 30, 110))
        d.drive("TOOK", 1)
        yield from d.wait("STEP", 0)
        if symbol == OPEN:
            break
        if symbol == last:
            bad = bad or d.fault != "accepts_repeat"
        else:
            bits.append(1 if (symbol - last) % 3 == 1 else 0)
        last = symbol
        yield from d.sleep(d.span(2, 30, 110))
        d.drive("TOOK", 0)

    # the decision; TOOK falls and the reply opens independently of each other
    end = d.t
    reply, check, back = decide(d, txn, bits, bad)
    todo = [(end + d.span(2, 30, 110), 0)]
    if reply is not None:
        todo.append((end + (300 if d.fault == "late_reply" else d.span(30, 75, 125)), 1))
    for tick, opening in sorted(todo):
        yield from d.until(tick)
        if opening:
            put(d, C)
        else:
            d.drive("TOOK", 0)
    if reply is None:
        return back

    # the reply
    value = check_value(reply, START if d.fault == "unchained_check" else check)
    if d.fault == "wrong_check":
        value ^= 0x010
    symbol, symbols = C, []
    for b in reply + [(value >> i) & 1 for i in range(11, -1, -1)]:
        if d.fault == "turns_reversed":
            b ^= 1
        symbol = (symbol + (1 if b else 2)) % 3
        symbols.append(symbol)
    for symbol in symbols + [OPEN]:
        yield from d.wait("STEP", 1)
        yield from d.sleep(d.span(2, 10, 40))
        put(d, symbol)
        yield from d.sleep(2 if d.fault == "unsettled" else d.span(14, 24, 60))
        d.drive("TOOK", 1)
        yield from d.wait("STEP", 0)
        yield from d.sleep(d.span(2, 30, 110))
        d.drive("TOOK", 0)
    return back
