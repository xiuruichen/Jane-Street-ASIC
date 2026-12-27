"""Maypole hub (the device), built from sheet.md alone. Places marked [n] refer to the numbers in reader_notes.md."""

WIRES = ("A", "B", "C", "D", "E")
STATES = ("AB", "CD", "AE", "BC", "DE", "AC", "BD", "CE", "AD", "BE")
NUMBER = {frozenset(s): i for i, s in enumerate(STATES)}
MARKER = 9

LAG = 3                 # the device sees an edge this many ticks late
SETTLE = 30             # look this long after the first edge: skew ends at 8, the next step starts at 64 or later

READY_HIGH_MAX = 50_000 # [1] 11 exchanges at this maximum fit into the run limit


def setup(d):
    d.drive("READY", 0)


def state(d):
    return NUMBER[frozenset(n for n in WIRES if d.level(n))]


def lower_ready(d, first):
    """READY falls at most 300 ticks after the first edge of the message, beside the reception."""
    fall = first + d.span(LAG + 2, 150, 300)            # [2] this device cannot react in less than 5 ticks
    yield from d.until(fall - 1)                        # a level driven now is on the wire one tick later
    d.drive("READY", 0)


def rot(x):
    """L(x): bit 2 -> bit 0, bit 1 -> bit 2, bit 0 -> bit 1."""
    return (x << 1 | x >> 2) & 7


def check_digits(rows, f0, f1):
    flaws = 0
    for r, (d0, d1, d2, d3, g) in enumerate(rows):
        if g != d0 ^ rot(d1) ^ rot(rot(d2)) ^ d3 ^ r:
            flaws |= 1 << r
        f0 ^= d0 ^ d1
        f1 ^= d2 ^ d3
    return flaws | (256 if f0 else 0) | (512 if f1 else 0)


def contents(kind, words):
    if kind == 1:
        return [w - 4096 if w & 2048 else w for w in words]
    if kind == 2:
        return [4096 * words[0] + words[1], words[2]]
    if kind == 3:
        return "".join(chr(32 + (w >> 6)) + chr(32 + (w & 63)) for w in words)
    return None


def transact(d, txn, k):
    called = d.t
    old = state(d)                                      # the wires rest in the last state reached

    delay = d.span(0, 600, READY_HIGH_MAX)
    yield from d.until(called + delay - 1)
    d.drive("READY", 1)

    symbols, markers, left = [], 0, None                # left: steps still to come once the foot has begun
    while left != 0:
        yield from d.change(WIRES)
        if not markers:
            d.spawn(lower_ready(d, d.t - LAG))
        yield from d.sleep(SETTLE)
        new = state(d)
        size = (new - old) % 10
        old = new
        if left is not None:
            left -= 1
        if size == MARKER:
            markers += 1
            if markers == 2:
                left = 2
        else:
            symbols.append(size - 1)

    f0, f1 = symbols[-2:]
    rows = [symbols[i:i + 5] for i in range(0, len(symbols) - 2, 5)]
    words = [512 * r[0] + 64 * r[1] + 8 * r[2] + r[3] for r in rows]
    kind, station, serial = words[0] >> 9, words[0] >> 5 & 15, words[0] & 31

    if txn["station"] not in (15, station):
        return None
    return {
        "kind": kind,
        "station": station,
        "serial": serial,
        "data": contents(kind, words[1:]),
        "flaws": check_digits(rows, f0, f1),
    }
