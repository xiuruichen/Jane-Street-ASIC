"""Reference device for PINCER: the dosing controller."""

FAULTS = {
    "bad_check": "check bits",                 # band groups made even instead of odd
    "late_reply": "too late",                  # reacts after the deadline
    "long_seal": "closing pulse lasted",       # SEAL pulse outside its tolerance
    "amount_reversed": "order field amount",   # least significant bit first
    "ends_swapped": "order field",             # back bit in the high half, front bit in the low half
    "skip_last": "never took place",           # the last exchange is left out
    "seals_never": "NEVER answer",             # closing pulse where none is allowed
    "wrong_value": "return value",             # returns a wrong number
    "trusts_damaged": "closing pulse lasted",  # ignores the check bits of a TAKEN answer
    "trusts_stale": "closing pulse lasted",    # ignores the echoed try and head of a TAKEN answer
    "trusts_never": "no closing pulse",        # obeys every NEVER without looking at check bits, try and head
    "trusts_busy": "pause",                    # obeys every BUSY without looking at check bits, try and head
    "busy_forever": "BUSY answer in try 2",    # wants to repeat after a BUSY even when no try is left
    "returns_early":"returned before",        # returns before the order is sealed on the wires
    "ignores_busy": "pause",                   # always pauses 600 ticks
    "floor_off_by_one": "equal to floor",      # drops the order when left equals floor
}

LAST = 7      # number of the last exchange, only used by the fault "skip_last"


def setup(d):
    d.drive("CALL", 0)
    d.drive("ORD", 0)


def to_bits(value, width):
    return [(value >> (width - 1 - i)) & 1 for i in range(width)]


def to_int(bits):
    v = 0
    for b in bits:
        v = v * 2 + b
    return v


def check_bits(payload):
    stair, band = [0] * 5, [1] * 3
    for i, b in enumerate(payload):
        r = i // 5
        stair[(i + 2 * r) % 5] ^= b
        band[r % 3] ^= b
    return stair + band


def order_frame(d, txn, n):
    amount = to_bits(txn["amount"], 14)
    if d.fault == "amount_reversed":
        amount.reverse()
    p = to_bits(txn["kind"], 2) + to_bits(n, 2) + to_bits(txn["head"], 4) + amount + to_bits(txn["rate"], 10)
    c = check_bits(p)
    if d.fault == "bad_check":
        c = c[:5] + [1 - b for b in c[5:]]
    return p + c


def send(d, frame):
    """Sends the order; returns the tick at which the last BEAT fall was seen."""
    if d.fault == "ends_swapped":
        frame = frame[::-1]
    seen = d.t
    for h in range(40):
        seen = yield from d.edge("BEAT", "fall" if h % 2 else "rise")
        yield from d.sleep(d.span(1, 2, 10))
        d.drive("ORD", frame[39 - h // 2 if h % 2 else h // 2])
    yield from d.until(seen + d.span(70, 86, 104))
    d.drive("ORD", 0)
    return seen


def listen(d, order_end):
    """Returns (bits, tick of the last BEAT fall as seen), or (None, None) if the head is silent."""
    limit = order_end + d.span(2312, 2396, 2480)
    seen = yield from d.edge("BEAT", "rise", limit - d.t)
    if seen is None:
        return None, None
    bits = [0] * 32
    for h in range(32):
        if h:
            seen = yield from d.edge("BEAT", "fall" if h % 2 else "rise")
        yield from d.sleep(30)
        bits[31 - h // 2 if h % 2 else h // 2] = d.level("TELL")
    return bits, seen


def pulse(d, lo, nominal, hi):
    d.drive("ORD", 1)
    yield from d.sleep(d.span(lo, nominal, hi))
    d.drive("ORD", 0)
    yield from d.sleep(d.span(46, 60, 74))


def seal_later(d):
    """Only for the fault "returns_early"."""
    yield from pulse(d, 106, 120, 134)
    d.drive("CALL", 0)


def transact(d, txn, k):
    if d.fault == "skip_last" and k == LAST:
        return {"result": "failed", "tries": 3, "value": None}
    if "fall" in d.mem:
        yield from d.until(d.mem["fall"] + d.span(510, 600, 900))

    for n in range(3):
        d.drive("CALL", 1)
        order_end = yield from send(d, order_frame(d, txn, n))
        bits, answer_end = yield from listen(d, order_end)

        verdict, value = None, None            # None: silence or not usable
        if bits is not None:
            said = to_int(bits[:2])
            sound = bits[24:] == check_bits(bits[:24]) or (d.fault == "trusts_damaged" and said == 0)
            mine = (to_int(bits[2:4]) == n and to_int(bits[4:8]) == txn["head"]) or (
                d.fault == "trusts_stale" and said == 0)
            blind = (d.fault, said) in (("trusts_busy", 1), ("trusts_never", 3))
            if (sound and mine) or blind:
                verdict, value = said, to_int(bits[8:24])
            yield from d.until(answer_end + d.span(112, 196, 400))
            if d.fault == "late_reply":
                yield from d.sleep(500)

        result, pause = None, 600
        if verdict == 3:
            result = "refused"
            if d.fault == "seals_never":
                yield from pulse(d, 106, 120, 134)
        elif verdict == 0:
            enough = value > txn["floor"] if d.fault == "floor_off_by_one" else value >= txn["floor"]
            if txn["kind"] == 3 or enough:
                result = "sealed"
                if d.fault == "returns_early":
                    d.spawn(seal_later(d))
                    d.mem["fall"] = d.t + 220
                    return {"result": result, "tries": n + 1, "value": value}
                if d.fault == "long_seal":
                    yield from pulse(d, 170, 170, 170)
                else:
                    yield from pulse(d, 106, 120, 134)
            else:
                result = "low"
                yield from pulse(d, 328, 360, 392)
        elif n < 2 or (d.fault == "busy_forever" and verdict == 1):
            if verdict == 1 and d.fault != "ignores_busy":
                pause += 200 * value
            yield from pulse(d, 216, 240, 264)
        else:
            result, value = "failed", None
            yield from pulse(d, 328, 360, 392)

        d.drive("CALL", 0)
        d.mem["fall"] = d.t
        if result is not None:
            yield from d.sleep(10)
            if d.fault == "wrong_value" and value is not None:
                value ^= 1
            return {"result": result, "tries": n + 1, "value": value}
        yield from d.sleep(d.span(pause - 80, pause, pause + 80))
        d.drive("CALL", 1)
