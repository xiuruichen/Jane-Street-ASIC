"""LADLE cartridge, built from sheet.md alone. Interface: see softbench.py.

All times in this file are ticks at which a change is VISIBLE on the wire. What the device drives at tick x is
visible at x + 1 (OWN), and it sees a wire 3 ticks late (LAG).
"""

LAG = 3
OWN = 1

LOOK, DRAW, NOTE, TELL = 0, 1, 2, 3
CARD, SHORT, GRANT, KEPT = 0, 1, 2, 3


def crc(c, b):
    c ^= b
    for _ in range(8):
        c = (c >> 1) ^ 0xD3 if c & 1 else c >> 1
    return c


def at(d, tick):
    """Wait so that what is driven next becomes visible at ``tick`` (or as soon as possible after it)."""
    yield from d.until(tick - OWN)


class Beats:
    """Gives the beats of one message (request or reply), the first rising edge being at tick ``rise``."""

    def __init__(self, d, rise):
        self.d, self.rise = d, rise
        self.fall = None                # last falling edge of BEAT
        self.held = False               # the cartridge is holding LINE low

    def byte(self, out, last):
        """Send ``out`` in the low halves and return the byte of the high halves. ``last``: last byte of the message."""
        d, got = self.d, 0
        for i in range(8):
            yield from at(d, self.rise)
            d.drive("BEAT", 1)
            if self.held:
                yield from at(d, self.rise + d.span(0, 8, 16))
                d.release("LINE")
                self.held = False

            self.fall = self.rise + d.span(48, 60, 80)
            yield from at(d, self.fall)
            # Shows LINE 4 ticks before the falling edge, at least 44 after the rising edge: the hub's bit is steady.
            if d.level("LINE") == 0:
                got |= 1 << i
            d.drive("BEAT", 0)

            if out >> i & 1:
                yield from at(d, self.fall + d.span(0, 8, 16))
                d.drive("LINE", 0)
                self.held = True

            self.rise = self.fall + d.span(48, 60, 100)     # after the last beat: the end of its low half
            if last and i == 7:
                yield from at(d, self.rise)
                if self.held:
                    d.release("LINE")
                    self.held = False
        return got


def setup(d):
    d.drive("BEAT", 0)
    d.drive("RDY", 0)
    d.release("LINE")


def transact(d, txn, k):
    stock = txn["stock"]
    hail = [txn["badge"], stock & 0xFF, stock >> 8, txn["heat"], txn["wear"]]
    card = list(txn["card"])

    # Ready and knock
    d.drive("RDY", 1)
    knock = (yield from d.edge("LINE", "fall")) - LAG
    first = knock + d.span(60, 200, 600)
    # Section 4 puts RDY low before the beats, the ranges of section 5 would allow it later: satisfy both.
    ready_low = min(knock + d.span(0, 40, 300), first - 1)
    yield from at(d, ready_low)
    d.drive("RDY", 0)

    # Request and hail
    beats = Beats(d, first)
    head = yield from beats.byte(hail[0], False)
    kind, tag, count = head & 3, head >> 2 & 7, head >> 5
    c = crc(crc(0x6D, head), hail[0])
    body = []
    for i in range(1, count + 1):
        b = yield from beats.byte(hail[i], i == count)
        body.append(b)
        c = crc(crc(c, b), hail[i])

    # Seal: both sides have let go of the last bits 100 ticks after the last falling edge, the seal starts after 130.
    yield from d.until(beats.fall + 115)
    yield from d.wait("LINE", 0)
    seal_end = (yield from d.edge("LINE", "rise")) - LAG

    # Meaning
    if kind == TELL:
        return {"kind": "tell", "tag": tag, "time": body[0] | body[1] << 8}
    if kind == LOOK:
        start = body[0]
        verdict, data = CARD, card[start:]
        result = {"kind": "look", "tag": tag, "from": start}
    elif kind == DRAW:
        amount = body[0] | body[1] << 8
        granted = amount <= stock
        rest = abs(stock - amount)
        verdict, data = GRANT if granted else SHORT, [rest & 0xFF, rest >> 8]
        result = {"kind": "draw", "tag": tag, "amount": amount, "granted": int(granted)}
    else:
        verdict, data = KEPT, []
        result = {"kind": "note", "tag": tag, "text": body}

    # Reply
    reply = [verdict | tag << 2 | len(data) << 5] + data
    for b in reply:
        c = crc(c, b)
    reply.append(c)
    beats = Beats(d, seal_end + d.span(60, 100, 140))
    for i, b in enumerate(reply):
        yield from beats.byte(b, i == len(reply) - 1)
    yield from d.until(beats.rise)      # end of the last low half
    return result
