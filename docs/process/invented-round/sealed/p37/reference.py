"""A correct RONDEL listener, with planted faults."""

FAULTS = {
    "wrong_check": "returned status",           # check computed with another start value
    "check_ignored": "returned status",         # a wrong check is not noticed
    "hears_foreign": "returned status",         # accepts messages of other rotors
    "strange_first": "returned status",         # looks for strange messages before foreign ones
    "late_busy": "RDY must be low at most",     # RDY falls too late
    "early_return": "returned before the exchange was over",
    "ready_too_soon": "before transact was called",
    "bit_order": "returned values",             # body bytes read bit 7 first
    "byte_order": "returned values",            # 16-bit numbers read high byte first
    "skip_last": "RDY never went high",         # the last exchange is left out
    "wrong_count": "returned bytes",            # counts a broken byte as a whole one
    "restarts_lost": "returned restarts",       # restarts are not reported
}

COUNT = 12
NAMES = {1: "BEAT", 2: "STRAIN", 3: "HEAT", 4: "LAST"}
LENGTHS = {1: (2,), 2: (2, 4, 6, 8, 10, 12), 3: (3,), 4: (0,)}


def setup(d):
    d.drive("RDY", 0)


def busy(d):
    yield from d.sleep(600 if d.fault == "late_busy" else d.span(10, 100, 350))
    d.drive("RDY", 0)


def number(bits):
    """Bit 0 comes first."""
    return sum(b << i for i, b in enumerate(bits))


def remainder(bits, start):
    r = start
    for b in bits:
        f = (r >> 15) ^ b
        r = (r << 1) & 0xFFFF
        if f:
            r ^= 0x755B
    return r


def signed(v):
    return v - 65536 if v & 0x8000 else v


def answer(status, restarts, count, kind=None, seq=None, values=None):
    return {"status": status, "restarts": restarts, "bytes": count, "kind": kind, "seq": seq, "values": values}


def judge_message(d, bits, rotor, restarts):
    count = len(bits) // 8
    start = 0xFFFF if d.fault == "wrong_check" else 0xC3A5
    sent = 0
    for b in bits[-16:]:
        sent = sent << 1 | b
    if remainder(bits[:-16], start) != sent and d.fault != "check_ignored":
        return answer("check", restarts, count)
    kind, n, seq = number(bits[5:8]), number(bits[8:12]), number(bits[12:16])
    strange = n not in LENGTHS.get(kind, ())
    if number(bits[0:5]) != rotor and d.fault != "hears_foreign" and not (strange and d.fault == "strange_first"):
        return answer("foreign", restarts, count)
    body = []
    for i in range(16, 16 + 8 * n, 8):
        one = bits[i:i + 8]
        body.append(number(one[::-1] if d.fault == "bit_order" else one))
    if strange:
        return answer("strange", restarts, count, None, seq, body)

    def word(i):
        lo, hi = body[i], body[i + 1]
        if d.fault == "byte_order":
            lo, hi = hi, lo
        return lo | hi << 8

    if kind == 1:
        values = [word(0)]
    elif kind == 2:
        values = [signed(word(i)) for i in range(0, n, 2)]
    elif kind == 3:
        values = [body[0], signed(word(1))]
    else:
        values = []
    return answer("ok", restarts, count, NAMES[kind], seq, values)


def transact(d, txn, k):
    if d.fault == "skip_last" and k == COUNT - 1:
        yield from d.sleep(1000)
        return answer("cut", 0, 0)

    yield from d.sleep(d.span(800, 1500, 4000))         # the values arrive over the slow link
    d.drive("RDY", 1)
    yield from d.wait("RIM", 1)
    last = d.t
    d.spawn(busy(d))

    bits, letter, bars, out = [], 1, 0, None
    while out is None:
        restarts = 0 if d.fault == "restarts_lost" else max(0, bars - 1)
        if (yield from d.change("RIM", 500)) is None:
            extra = 1 if d.fault == "wrong_count" else 0
            out = answer("cut", restarts, len(bits) // 8 + extra)
            break
        gap, last = d.t - last, d.t
        if gap >= 227:                                  # a bar: begin afresh
            bits, letter = [], 1
            bars += 1
            continue
        new = 0 if gap < 88 else 1 if gap < 136 else 2
        step, letter = (new - letter) % 3, new
        if step == 0:
            out = answer("slip", restarts, len(bits) // 8)
            break
        bits.append(step - 1)
        if len(bits) >= 16 and len(bits) == 8 * (number(bits[8:12]) + 4):
            out = judge_message(d, bits, txn["rotor"], restarts)

    if d.fault != "early_return":
        while True:                                     # wait until the line has been low long enough
            yield from d.wait("RIM", 0)
            if (yield from d.change("RIM", d.span(504, 600, 700))) is None:
                break
    if d.fault == "ready_too_soon":
        d.drive("RDY", 1)
        yield from d.sleep(40)
        d.drive("RDY", 0)
    return out
