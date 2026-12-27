"""PLEDGE controller (the device), built from sheet.md alone.

Time base: a level driven at tick c is on the wire at c + 1, and a wire change at tick x is seen at x + 3.
Edge ticks kept here are the ticks of the drive() call ("command ticks"); the wire is always one tick later.
"""

ASK, ASK_REPEATED, AGAIN, SEAL, DROP = 0x35, 0x36, 0x17, 0x5A, 0x69
OFFER, REFUSE, RECEIPT = 0xB4, 0x8D, 0xE2
LENGTH = {OFFER: 10, REFUSE: 5, RECEIPT: 8}
ORDER = (7, 0, 6, 1, 5, 2, 4, 3)        # bits of a byte in the order on the wire
SEED_DEVICE, SEED_PEER, POLY = 0x51E7, 0xAE18, 0x0163

OUT_LAG = 1                             # drive() -> level on the wire
IN_LAG = 3                              # level on the wire -> seen by the device
BECKON_MAX = 1800                       # T6
BECKON_MARGIN = 20                      # far below T13, only guards against an off-by-one at the limit


def check_field(data, reg):
    for byte in data:
        for b in ORDER:
            x = (reg >> 15) ^ ((byte >> b) & 1)
            reg = (reg << 1) & 0xFFFF
            if x:
                reg ^= POLY
    return reg


def low_high(value):
    return [value & 0xFF, value >> 8]


def word(data, at):
    return data[at] | data[at + 1] << 8


def setup(d):
    d.drive("CK", 0)                    # DQ stays undriven
    d.mem["quiet_until"] = 0            # earliest command tick of the next ASK's first rise


def send(d, body, rise, t4):
    """Send a frame whose first rise is commanded at tick ``rise``. Returns the tick of its last fall."""
    data = body + low_high(check_field(body, SEED_DEVICE))
    bits = []
    for i, byte in enumerate(data):
        end = int(i == len(data) - 1)
        bits += [(byte >> b) & 1 for b in ORDER] + [end, 1 - end]

    yield from d.until(rise - t4)                               # T4
    d.drive("DQ", bits[0])
    edge = rise
    for i, bit in enumerate(bits):
        if i:
            half = d.span(50, 60, 70)                           # T1
            yield from d.until(edge + d.span(15, 30, half - 15))    # T3, and T2 before the next edge
            d.drive("DQ", bit)
            edge += half
        yield from d.until(edge)
        d.drive("CK", 1 - i % 2)
    yield from d.until(edge + d.span(20, 40, 60))               # T5
    d.release("DQ")
    return edge


def receive(d, last):
    """Wait for the beckon after our last fall ``last`` and clock the peer's frame in.

    Returns None for silence, else (bytes, whole, tick of the last fall). ``whole``: ended with a proper E = 1.
    """
    limit = last + OUT_LAG + BECKON_MAX + IN_LAG + BECKON_MARGIN
    seen = yield from d.wait("DQ", 1, limit - d.t)
    if seen is None:
        return None
    edge = seen - IN_LAG + d.span(100, 200, 300) - OUT_LAG      # T7, counted on the wire
    data = []
    while True:
        bits = []
        for i in range(10):
            if data or i:
                edge += d.span(50, 60, 70)                      # T1
            yield from d.until(edge)
            d.drive("CK", 1 - i % 2)
            yield from d.until(edge + OUT_LAG + IN_LAG)         # now we see DQ as it was at the edge (T8 >= 6)
            bits.append(d.level("DQ"))
        data.append(sum(bit << b for bit, b in zip(bits, ORDER)))
        e, not_e = bits[8], bits[9]
        if e == not_e:
            return data, False, edge
        if e:
            return data, True, edge
        if len(data) == 10:
            return data, False, edge


def good(data, whole, tag, kinds):
    return (whole and data[0] in kinds and len(data) == LENGTH[data[0]] and data[1] == tag
            and check_field(data[:-2], SEED_PEER) == word(data, len(data) - 2))


def reply_times(d, last):
    """First rise (T11) and T4 of a reply; T4 is cut where it would break T10."""
    gap = d.span(120, 240, 420)
    return last + gap, min(d.span(30, 60, 200), gap - 60)


def result(state, second, amount=None, wait=None, given=None, left=None, reason=None):
    return {"state": state, "second": second, "amount": amount, "wait": wait,
            "given": given, "left": left, "reason": reason}


def transact(d, txn, k):
    tag = txn["tag"]
    fields = [tag, txn["well"]] + low_high(txn["amount"])
    second = 0

    def over(last, silent=False):
        d.mem["quiet_until"] = last + (2400 if silent else 300)     # T15, T14

    t4 = d.span(30, 60, 200)
    last = yield from send(d, [ASK] + fields, max(d.t + t4, d.mem["quiet_until"]), t4)

    while True:
        got = yield from receive(d, last)
        if got is None:
            if second:
                over(last, silent=True)
                return result("silent", second)
            second = 1
            rise = last + d.span(2400, 2700, 3000)                  # T12; T13 holds since T4 <= 200
            last = yield from send(d, [ASK_REPEATED] + fields, rise, d.span(30, 60, 200))
            continue
        data, whole, last = got
        if good(data, whole, tag, (OFFER, REFUSE)):
            break
        if second:
            over(last)
            return result("garbled", second)
        second = 1
        rise, t4 = reply_times(d, last)
        last = yield from send(d, [AGAIN, tag], rise, t4)

    if data[0] == REFUSE:
        over(last)
        return result("refused", second, reason=data[2])

    amount, wait, token = word(data, 2), word(data, 4), word(data, 6)
    cause = (1 if amount < txn["least"] else 0) + (2 if wait > txn["most"] else 0)
    rise, t4 = reply_times(d, last)
    if cause:
        last = yield from send(d, [DROP, tag, cause], rise, t4)
        over(last)
        return result("declined", second, amount, wait)

    last = yield from send(d, [SEAL, tag] + low_high((token + amount) & 0xFFFF), rise, t4)
    got = yield from receive(d, last)
    if got is None:
        over(last, silent=True)
        return result("unsure", second, amount, wait)
    data, whole, last = got
    over(last)
    if not good(data, whole, tag, (RECEIPT,)):
        return result("unsure", second, amount, wait)
    return result("done", second, amount, wait, word(data, 2), word(data, 4))
