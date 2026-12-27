"""Dramline device (dispenser), built from sheet.md alone."""

LINE = "LINE"
SEEN_LATE = 3       # the bench shows a wire to the device 3 ticks late
DRIVE_LATE = 1      # what the device drives is on the wire one tick later

ASK, GRANT, PART, BARRED, TAKE, LEAVE, RECEIPT = 1, 2, 3, 4, 5, 6, 7


class Check:
    """Registers p and q; they run through all messages of one exchange."""

    def __init__(self):
        self.p, self.q = 0x5A, 0xC3

    def feed(self, data):
        for x in data:
            s = (self.p + x) & 0xFF
            self.p = ((s << 3) | (s >> 5)) & 0xFF
            self.q = ((self.q ^ self.p) * 5 + 1) & 0xFF


def low_first(value):
    return [value & 0xFF, value >> 8]


def data_classes(data):
    """Classes of all data runs of these bytes. The anchor before them is class 0."""
    out, c = [], 0
    for byte in data:
        for shift in (0, 2, 4, 6):
            c = (c + 1 + ((byte >> shift) & 3)) % 5
            out.append(c)
    return out


def send(d, chk, kind, body, start):
    """Send one message; its first drive is at tick ``start``. Ends at the tick at which the closer is let go."""
    data = [kind << 4 | len(body)] + body
    chk.feed(data)
    data += [chk.p, chk.q]

    runs = [d.span(300, 320, 340), d.span(52, 60, 68)]
    for c in data_classes(data):
        runs.append(d.span(52 + 40 * c, 60 + 40 * c, 68 + 40 * c))
    runs.append(d.span(400, 420, 440))

    t = start
    yield from d.until(t)
    for i, ticks in enumerate(runs):        # even runs are low, odd runs are high
        if i % 2 == 0:
            d.drive(LINE, 0)
        else:
            d.release(LINE)
        t += ticks
        yield from d.until(t)
    d.release(LINE)


def receive(d, chk):
    """Receive one message. Returns (kind, body, tick at which the device saw its last rising edge)."""
    last = yield from d.edge(LINE, "fall")          # opener begins
    last = yield from d.edge(LINE, "rise")          # anchor begins
    last = yield from d.edge(LINE, "fall")          # first data run begins
    dibits, before = [], 0
    while True:
        yield from d.change(LINE)
        ticks, last = d.t - last, d.t
        if ticks > 314:                             # between class 4 (228) and closer (400)
            break
        c = (ticks - 40) // 40                      # borders half-way between the nominal lengths
        dibits.append((c - before - 1) % 5)
        before = c
    data = [dibits[i] | dibits[i + 1] << 2 | dibits[i + 2] << 4 | dibits[i + 3] << 6
            for i in range(0, len(dibits) - 3, 4)]
    size = data[0] & 15
    chk.feed(data[:1 + size])                       # the received check bytes need not be verified
    return data[0] >> 4, data[1:1 + size], last


def setup(d):
    d.release(LINE)


def transact(d, txn, k):
    want, least = txn["want"], txn["least"]
    chk = Check()

    # The sheet only says "within 120,000 ticks". A short pause lets the peer notice the call first.
    start = d.t + d.span(10, 200, 2000)
    yield from send(d, chk, ASK, [txn["bay"]] + low_first(txn["job"]) + low_first(want), start)

    kind, body, end = yield from receive(d, chk)
    if kind == BARRED:
        return {"result": "barred", "reason": body[0]}

    lease = body[0]
    # reaction time counts from edge to edge on the wire
    start = end - SEEN_LATE + d.span(80, 240, 480) - DRIVE_LATE
    if kind == GRANT:
        result, amount = "full", want
    else:
        result, amount = "part", body[1] | body[2] << 8
        if amount < least:
            yield from send(d, chk, LEAVE, [lease], start)
            yield from d.edge(LINE, "rise")         # the exchange ends with this edge on the wire
            return {"result": "declined", "offer": amount}

    yield from send(d, chk, TAKE, [lease] + low_first(amount), start)
    kind, body, end = yield from receive(d, chk)
    return {"result": result, "amount": amount,
            "left": body[0] | body[1] << 8, "serial": body[2] | body[3] << 8}
