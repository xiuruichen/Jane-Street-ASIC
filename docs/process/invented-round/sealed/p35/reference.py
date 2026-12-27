"""A correct PLEDGE controller, with planted faults."""

FAULTS = {
    "bad_check": "check field should be",
    "late_reply": "did not begin within 420",
    "slow_clock": "clock level lasted longer",
    "byte_order": "it should carry",
    "bit_order": "it should carry",
    "skip_last": "was not completed",
    "answer_refuse": "must not be answered",
    "wrong_return": "transact returned wait",
    "late_release": "did not let go of DQ",
    "no_repeat": "repeated ASK",
    "accept_all": "it should carry",
    "any_offer": "frame",                               # takes every 10-byte answer for an OFFER
    "any_receipt": "transact returned state",           # takes every 8-byte frame after the SEAL for a RECEIPT
}

LAG = 3                 # the device sees a wire this many ticks late
EXCHANGES = 12
WIRE = (7, 0, 6, 1, 5, 2, 4, 3)
KINDS = {0xB4: 10, 0x8D: 5, 0xE2: 8}


def check16(data, start):
    """Bytewise form: the register takes eight wire bits at once."""
    c = start
    for b in data:
        folded = 0
        for n in WIRE:
            folded = folded << 1 | (b >> n & 1)
        top = (c >> 8) ^ folded
        c = (c & 0xFF) << 8 ^ top << 8 ^ top << 6 ^ top << 5 ^ top << 1 ^ top
    return c


def word(v):
    return [v & 255, v >> 8]


# the numbers printed on the sheet
for _data, _start, _want in (
        ("174C", 0x51E7, 0xC5CC), ("354C05DC05", 0x51E7, 0xCE82), ("B44CAA054001E5BE", 0xAE18, 0x99BA),
        ("5A4C8FC4", 0x51E7, 0x41B7), ("E24CA805204E", 0xAE18, 0x20D6)):
    _got = check16(bytes.fromhex(_data), _start)
    assert _got == _want, "sheet example %s: check is %04X, the sheet says %04X" % (_data, _got, _want)


def setup(d):
    d.drive("CK", 0)
    d.release("DQ")


def level_time(d):
    return 90 if d.fault == "slow_clock" else d.span(50, 60, 70)


def send(d, body, first, free=0):
    """Send a frame whose first rise is on the wire at tick ``first``. Returns the tick of the last fall."""
    c = check16(body, 0x51E7)
    if d.fault == "bad_check":
        c ^= 0x0100
    data = list(body) + word(c)
    order = (7, 3, 6, 2, 5, 1, 4, 0) if d.fault == "bit_order" else WIRE
    bits = []
    for i, b in enumerate(data):
        end = int(i == len(data) - 1)
        bits += [b >> n & 1 for n in order] + [end, 1 - end]
    lead = min(d.span(30, 60, 200), first - free)
    yield from d.until(first - lead - 1)
    d.drive("DQ", bits[0])
    e = last = first
    for i in range(len(bits)):
        yield from d.until(e - 1)
        d.drive("CK", 1 - i % 2)
        last = e
        if i + 1 < len(bits):
            length = level_time(d)
            yield from d.until(e + d.span(15, 25, length - 15) - 1)
            d.drive("DQ", bits[i + 1])
            e += length
    yield from d.until(last + (90 if d.fault == "late_release" else d.span(20, 40, 60)) - 1)
    d.release("DQ")
    return last


def receive(d, last):
    """Returns (bytes or None if the hinges were wrong, tick of the last fall), or None after silence."""
    up = yield from d.wait("DQ", 1, last + 2100 - d.t)
    if up is None:
        return None
    e = up - LAG + d.span(100, 200, 300)
    data = []
    while True:
        bits = []
        for i in range(10):
            yield from d.until(e - 1)
            bits.append(d.level("DQ"))
            d.drive("CK", 1 - i % 2)
            last = e
            e += level_time(d)
        data.append(sum(b << n for b, n in zip(bits, WIRE)))
        if bits[8] == bits[9]:
            return None, last
        if bits[8]:
            return data, last
        if len(data) == 10:
            return None, last


def good(data, tag, kinds, blind=None):
    """blind: a length for which the kind is not looked at (planted faults only)."""
    if data is None or len(data) < 4:
        return False
    fits = data[0] in kinds and len(data) == KINDS[data[0]]
    return (fits or len(data) == blind) and data[1] == tag and word(check16(data[:-2], 0xAE18)) == data[-2:]


def transact(d, txn, k):
    res = {"state": None, "second": 0, "amount": None, "wait": None, "given": None, "left": None, "reason": None}
    if d.fault == "skip_last" and k == EXCHANGES - 1:
        res["state"] = "silent"
        return res
    tag = txn["tag"]
    amount = word(txn["amount"])
    if d.fault == "byte_order":
        amount.reverse()
    ask = [tag, txn["well"]] + amount

    def reply(body, last):
        first = last + (520 if d.fault == "late_reply" else d.span(120, 240, 420))
        return (yield from send(d, body, first, last + 60))

    def finish(state, tick, pause=300):
        res["state"] = state
        yield from d.until(tick + pause)
        return res

    last = yield from send(d, [0x35] + ask, d.t + 220)
    while True:
        got = yield from receive(d, last)
        if got is None:
            if res["second"] or d.fault == "no_repeat":
                return (yield from finish("silent", last, 2400))
            res["second"] = 1
            last = yield from send(d, [0x36] + ask, last + d.span(2400, 2700, 3000), last + 2100)
            continue
        data, last = got
        if good(data, tag, (0xB4, 0x8D), 10 if d.fault == "any_offer" else None):
            break
        if res["second"]:
            return (yield from finish("garbled", last))
        res["second"] = 1
        last = yield from reply([0x17, tag], last)

    if data[0] == 0x8D:
        res["reason"] = data[2]
        if d.fault == "answer_refuse":
            last = yield from reply([0x69, tag, 0], last)
        return (yield from finish("refused", last))

    offered, wait, token = (data[i] | data[i + 1] << 8 for i in (2, 4, 6))
    res["amount"], res["wait"] = offered, wait + (d.fault == "wrong_return")
    cause = (offered < txn["least"]) + 2 * (wait > txn["most"])
    if cause and d.fault != "accept_all":
        last = yield from reply([0x69, tag, cause], last)
        return (yield from finish("declined", last))
    last = yield from reply([0x5A, tag] + word((token + offered) & 0xFFFF), last)
    got = yield from receive(d, last)
    if got is None:
        return (yield from finish("unsure", last, 2400))
    data, last = got
    if not good(data, tag, (0xE2,), 8 if d.fault == "any_receipt" else None):
        return (yield from finish("unsure", last))
    res["given"], res["left"] = data[2] | data[3] << 8, data[4] | data[5] << 8
    return (yield from finish("done", last))
