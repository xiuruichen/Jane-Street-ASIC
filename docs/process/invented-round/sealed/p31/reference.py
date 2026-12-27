"""A correct SKIVE receiver (see sheet.md), with planted faults."""

FAULTS = {
    "check_rule": "status must be",                 # rotates by 2 instead of 3 in the check rule
    "bit_order": "status must be",                  # takes the bits of a half-byte in reverse
    "byte_order": "values must be",                 # takes 16-bit values high byte first
    "unsigned": "values must be",                   # returns signed values as unsigned ones
    "ready_late": "READY is still high",            # lowers READY after the limit
    "stray": "READY went low before the start mark",        # takes a stray pulse for a start mark
    "second_stray": "READY went low before the start mark",     # ignores only the first stray pulse of an exchange
    "ready_again": "was requested",                 # raises READY again without a new request
    "impatient": "before the message was over",     # does not wait for the end after a wrong length
    "returns_early": "transact returned before",    # returns with the status; the next transact waits for the end
    "short_quiet": "transact returned before",      # takes the message to be over after 450 low ticks
    "unknown_first": "status must be 'other'",      # tests for unknown messages before it looks at the unit
    "unit_before_check": "status must be 'check'",      # looks at the unit before the check bytes
    "unknown_before_check": "status must be 'check'",   # tests for unknown messages before the check bytes
    "check_before_closing": "status must be 'broken'",  # looks at the check bytes before the closing slot
    "last_left_out": "READY never went high",       # skips the last exchange
    "takes_other": "status must be 'other'",        # accepts messages for other units
    "no_closing": "status must be 'broken'",        # does not look at the closing slot
}

LAST = 11


def setup(d):
    d.drive("READY", 0)


def rotl(x, r):
    return ((x << r) | (x >> (8 - r))) & 255


def result(status, unit=None, kind=None, serial=None, values=None):
    return {"status": status, "unit": unit, "kind": kind, "serial": serial, "values": values}


class Slots:
    """Reads the level in the middle of each slot; every edge sets the slot time anew."""

    def __init__(self, d, edge):
        self.d, self.edge, self.n = d, edge, 0

    def next(self):
        d = self.d
        while True:
            left = self.edge + 60 * self.n + 30 - d.t
            if left <= 0:
                break
            if (yield from d.change("LINE", left)) is not None:
                self.edge, self.n = d.t, 0
        self.n += 1
        return d.level("LINE")


def lower_ready(d):
    if d.fault == "ready_late":
        yield from d.sleep(450)
    else:
        yield from d.sleep(d.span(10, 100, 280))
    d.drive("READY", 0)


def start_mark(d):
    """Returns the tick at which the high part of the start mark ended."""
    skipped = 0
    while True:
        rise = yield from d.edge("LINE", "rise")
        fall = yield from d.edge("LINE", "fall")
        if fall - rise > 230 or d.fault == "stray" or d.fault == "second_stray" and skipped:
            return fall
        skipped += 1


def receive(d, txn, slots):
    for _ in range(2):
        yield from slots.next()
    data, prev, need = [], 0, 3
    p, q = txn["site"] >> 8, txn["site"] & 255
    while len(data) < need:
        byte = 0
        for _ in range(2):
            if (yield from slots.next()) == prev:
                return result("broken")
            d3 = yield from slots.next()
            d2 = yield from slots.next()
            if (yield from slots.next()) == d2:
                return result("broken")
            d1 = yield from slots.next()
            d0 = yield from slots.next()
            prev = d0
            if d.fault == "bit_order":
                d3, d2, d1, d0 = d0, d1, d2, d3
            byte = byte << 4 | d3 << 3 | d2 << 2 | d1 << 1 | d0
        data.append(byte)
        if len(data) == 3:
            if byte > 16:
                return result("length")
            need = 5 + byte
        if len(data) <= max(3, need - 2):
            p = (rotl(p ^ byte, 2 if d.fault == "check_rule" else 3) + q) & 255
            q = rotl(q ^ p, 1)
    unit, kind, serial, n, body = data[0] >> 4, data[0] & 15, data[1], data[2], data[3:-2]
    known = (kind, n) in ((1, 4), (3, 3), (4, 0)) or kind == 2 and n >= 2 and n % 2 == 0
    closing = yield from slots.next()
    if d.fault == "check_before_closing" and data[-2:] != [p, q]:
        return result("check")
    if closing == prev and d.fault != "no_closing":
        return result("broken")
    if d.fault == "unit_before_check" and unit not in (txn["unit"], 15):
        return result("other", unit)
    if d.fault == "unknown_before_check" and not known and data[-2:] != [p, q]:     # intact ones are still judged rightly
        return result("unknown", unit, kind, serial, body)
    if data[-2:] != [p, q]:
        return result("check")
    if d.fault == "unknown_first" and not known:
        return result("unknown", unit, kind, serial, body)
    if unit not in (txn["unit"], 15) and d.fault != "takes_other":
        return result("other", unit)
    if not known:
        return result("unknown", unit, kind, serial, body)

    def u16(i):
        lo, hi = body[i], body[i + 1]
        return lo << 8 | hi if d.fault == "byte_order" else hi << 8 | lo

    def s16(i):
        x = u16(i)
        return x - 65536 if x >= 32768 and d.fault != "unsigned" else x

    if kind == 1:
        values = [u16(0), s16(2)]
    elif kind == 2:
        values = [s16(i) for i in range(0, n, 2)]
    elif kind == 3:
        values = [body[0], u16(1)]
    else:
        values = []
    return result("good", unit, kind, serial, values)


def quiet(d):
    """Wait until LINE has been low long enough."""
    while True:
        yield from d.wait("LINE", 0)
        low = 450 if d.fault == "short_quiet" else d.span(570, 600, 900)
        if (yield from d.change("LINE", low)) is None:
            return


def transact(d, txn, k):
    if d.fault == "last_left_out" and k == LAST:
        return result("broken")
    if d.fault == "returns_early" and k:
        yield from quiet(d)
    yield from d.sleep(d.span(20, 800, 4000))       # loading the values
    d.drive("READY", 1)
    fall = yield from start_mark(d)
    d.spawn(lower_ready(d))
    reply = yield from receive(d, txn, Slots(d, fall))
    if d.fault == "ready_again":
        d.drive("READY", 1)
    if d.fault == "returns_early" or d.fault == "impatient" and reply["status"] == "length":
        return reply
    yield from quiet(d)
    return reply
