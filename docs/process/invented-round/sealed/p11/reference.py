"""A correct LADLE cartridge, with planted faults."""

FAULTS = {
    "bad_check": "check byte",
    "late_reply": "reply deadline",
    "short_high": "BEAT was high for",
    "slow_release": "let go of LINE after the next rising edge",
    "hail_bit_order": "hail was",
    "body_byte_order": "reply body",
    "refuses_exact": "reply header",
    "answers_tell": "must not be answered",
    "skips_last": "never took place",
    "early_ready": "before transact was called",
    "wrong_return": "it should return",
    "ignores_seal": "before the end of the seal",
    "returns_early": "before the last low half",
}

LAG = 3             # the device sees every wire this much late
LAST = 9            # number of the last exchange, for the fault "skips_last"


def update(c, b):
    c ^= b
    for _ in range(8):
        c = (c >> 1) ^ 0xD3 if c & 1 else c >> 1
    return c


def setup(d):
    d.drive("BEAT", 0)
    d.drive("RDY", 0)
    d.release("LINE")


def beat(d, bit):
    """One beat. Returns the hub's bit. A pulled LINE is let go by the next beat, or by the caller after the last."""
    high = 30 if d.fault == "short_high" else d.span(48, 60, 80)
    d.drive("BEAT", 1)
    r = d.t
    yield from d.sleep(30 if d.fault == "slow_release" else d.span(0, 8, 16))
    d.release("LINE")
    yield from d.until(r + high)
    got = 1 - d.level("LINE")
    d.drive("BEAT", 0)
    f = d.t
    yield from d.sleep(d.span(0, 8, 16))
    if bit:
        d.drive("LINE", 0)
    yield from d.until(f + d.span(48, 60, 100))
    return got


def drop_ready(d, tick):
    yield from d.until(tick)
    d.drive("RDY", 0)


def last_beat(d, bit):
    yield from beat(d, bit)
    d.release("LINE")


def transact(d, txn, k):
    if d.fault == "skips_last" and k == LAST:
        return None
    stock = txn["stock"]
    hail = [txn["badge"], stock & 255, stock >> 8, txn["heat"], txn["wear"]]
    if d.fault == "hail_bit_order":
        hail = [int("{:08b}".format(b)[::-1], 2) for b in hail]

    d.drive("RDY", 1)
    yield from d.edge("LINE", "fall")
    knock = d.t - LAG
    d.spawn(drop_ready(d, knock + d.span(6, 40, 300) - 1))
    yield from d.until(knock + d.span(60, 200, 600) - 1)

    # request and hail
    c = 0x6D
    request = []
    need = 1
    while len(request) < need:
        mine, got = hail[len(request)], 0
        for i in range(8):
            got |= (yield from beat(d, mine >> i & 1)) << i
        request.append(got)
        c = update(update(c, got), mine)
        need = 1 + (request[0] >> 5)
    d.release("LINE")

    kind, tag, body = request[0] & 3, request[0] >> 2 & 7, request[1:]
    value = body[0] | body[1] << 8 if kind in (1, 3) else 0
    if kind == 0:
        verdict, out = 0, txn["card"][body[0]:]
        result = {"kind": "look", "tag": tag, "from": body[0]}
    elif kind == 1:
        granted = value < stock if d.fault == "refuses_exact" else value <= stock
        verdict, rest = (2, stock - value) if granted else (1, value - stock)
        out = [rest & 255, rest >> 8]
        if d.fault == "body_byte_order":
            out.reverse()
        result = {"kind": "draw", "tag": tag, "amount": value, "granted": int(granted)}
    elif kind == 2:
        verdict, out = 3, []
        result = {"kind": "note", "tag": tag, "text": body}
    else:
        verdict, out = 3, []
        result = {"kind": "tell", "tag": tag, "time": value}

    if kind == 3 and d.fault == "ignores_seal":
        return result

    # seal
    yield from d.edge("LINE", "fall")
    yield from d.edge("LINE", "rise")
    end = d.t - LAG

    if kind != 3 or d.fault == "answers_tell":
        reply = [verdict | tag << 2 | len(out) << 5] + list(out)
        for b in reply:
            c = update(c, b)
        reply.append(c ^ 0x10 if d.fault == "bad_check" else c)
        yield from d.until(end + (220 if d.fault == "late_reply" else d.span(60, 100, 140)) - 1)
        bits = [b >> i & 1 for b in reply for i in range(8)]
        for bit in bits[:-1]:
            yield from beat(d, bit)
        if d.fault == "returns_early":
            d.spawn(last_beat(d, bits[-1]))
            yield from d.sleep(20)
            return result
        yield from last_beat(d, bits[-1])

    if d.fault == "early_ready":
        yield from d.sleep(50)
        d.drive("RDY", 1)
    if d.fault == "wrong_return":
        result["tag"] ^= 1
    return result
