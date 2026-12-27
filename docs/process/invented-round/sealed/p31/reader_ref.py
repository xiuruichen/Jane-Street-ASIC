"""SKIVE receiver, built from sheet.md. Runs on softbench.py.

The bench shows LINE to the device 3 ticks late, and a level that the device drives appears one tick after the call.
Differences between two seen edges are exact; only READY limits need the correction of 4 ticks.
"""

MARK_SLOTS = 7              # 5 high + 2 low
NOMINAL_SLOT = 60
READY_FALL_MIN = 197        # after the seen rise of the mark: 201 on the wire (limit 200), and above any stray (180)
READY_FALL_MAX = 295        # after the seen fall of the mark: 299 on the wire (limit 300)
LONGEST_MARK = 5 * 63 + 4
QUIET = (560, 600, 1200)    # low time that ends a message; the sheet gives no upper limit, 1200 is my choice


class Broken(Exception):
    pass


def setup(d):
    d.drive("READY", 0)


def transact(d, txn, k):
    unit, site = txn["unit"], txn["site"]
    yield from d.sleep(30)                      # loading the values; the sheet gives no time for this
    d.drive("READY", 1)

    # A pulse that is still high after READY_FALL_MIN ticks is the start mark. Anything shorter is a stray pulse.
    while True:
        yield from d.wait("LINE", 1)
        rise = d.t
        if (yield from d.change("LINE", READY_FALL_MIN)) is None:
            break

    edges = yield from record(d, rise)
    return interpret(slots_of(edges), unit, site)


def record(d, rise):
    """Take down every edge until the message is over, and drop READY on the way. Returns [(ticks since rise, level)]."""
    edges = [(0, 1)]
    ready_at = rise + d.span(READY_FALL_MIN, 400, LONGEST_MARK + READY_FALL_MAX)
    quiet = d.span(*QUIET)
    over_at = None                              # known only while LINE is low
    while True:
        if ready_at is not None and d.t >= ready_at:
            d.drive("READY", 0)
            ready_at = None
        if over_at is not None and d.t >= over_at:
            return edges
        due = [x for x in (ready_at, over_at) if x is not None]
        if (yield from d.change("LINE", min(due) - d.t if due else None)) is None:
            continue
        level = d.level("LINE")
        edges.append((d.t - rise, level))
        over_at = None if level else d.t + quiet
        if len(edges) == 2 and ready_at is not None:        # end of the high part: now the latest moment is known
            ready_at = min(ready_at, d.t + READY_FALL_MAX)


def slots_of(edges):
    """Levels of all slots from the start mark to the last falling edge. Everything after that is low."""
    slots, slot, last = [], float(NOMINAL_SLOT), 0
    for (_, before), (t, _) in zip(edges, edges[1:]):
        i = round(t / slot)
        slots += [before] * (i - last)
        last = i
        slot = t / i                            # error at most 4/i ticks: better with every edge
    return slots


def rotl(x, r):
    return (x << r | x >> (8 - r)) & 0xFF


def check_bytes(site, data):
    p, q = site >> 8, site & 0xFF
    for b in data:
        p = (rotl(p ^ b, 3) + q) & 0xFF
        q = rotl(q ^ p, 1)
    return [p, q]


class Reader:
    def __init__(self, slots):
        self.slots, self.pos, self.prev = slots, MARK_SLOTS, 0

    def slot(self):
        self.prev = self.slots[self.pos] if self.pos < len(self.slots) else 0
        self.pos += 1
        return self.prev

    def opposite(self):
        """An E, M or closing slot: must differ from the slot before it."""
        before = self.prev
        if self.slot() == before:
            raise Broken

    def half(self):
        self.opposite()
        d3, d2 = self.slot(), self.slot()
        self.opposite()
        d1, d0 = self.slot(), self.slot()
        return d3 << 3 | d2 << 2 | d1 << 1 | d0

    def byte(self):
        high = self.half()
        return high << 4 | self.half()


def answer(status, unit=None, kind=None, serial=None, values=None):
    return {"status": status, "unit": unit, "kind": kind, "serial": serial, "values": values}


def interpret(slots, my_unit, site):
    r = Reader(slots)
    try:
        head = [r.byte() for _ in range(3)]
        n = head[2]
        if n > 16:
            return answer("length")
        rest = [r.byte() for _ in range(n + 2)]
        r.opposite()                            # closing slot
    except Broken:
        return answer("broken")
    payload, received = rest[:n], rest[n:]
    if received != check_bytes(site, head + payload):
        return answer("check")
    unit, kind, serial = head[0] >> 4, head[0] & 15, head[1]
    if unit not in (my_unit, 15):
        return answer("other", unit)
    values = values_of(kind, payload)
    if values is None:
        return answer("unknown", unit, kind, serial, payload)
    return answer("good", unit, kind, serial, values)


def u16(p, i):
    return p[i] | p[i + 1] << 8


def s16(p, i):
    v = u16(p, i)
    return v - 0x10000 if v & 0x8000 else v


def values_of(kind, p):
    """The values of a known message, or None if kind and length do not fit the table."""
    n = len(p)
    if kind == 1 and n == 4:
        return [u16(p, 0), s16(p, 2)]
    if kind == 2 and n >= 2 and n % 2 == 0:
        return [s16(p, i) for i in range(0, n, 2)]
    if kind == 3 and n == 3:
        return [p[0], u16(p, 1)]
    if kind == 4 and n == 0:
        return []
    return None
