"""Ringstep device, built from sheet.md alone. See reader_notes.md for the places where the sheet left a choice."""

LINES = ("D0", "D1", "D2")
TYPES = {"beacon": 32, "sample": 33, "series": 34, "note": 35}
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ .,-/?"

SEEN = 3        # the device sees a wire this many ticks late
OUT = 1         # a driven level is on the wire this many ticks later

# (min, nominal, max) in ticks, measured on the wires. The minima and nominals are the sheet's. The maxima are mine:
# the sheet has none for setup and hold, and its 100,000 for recovery and start cannot fit into a run of the bench
# (46 steps * 100,000 ticks, against at most 1,200,000 ticks for the whole run).
SETUP = (20, 40, 150)
HOLD = (10, 24, 150)
RECOVERY = (40, 70, 300)
START = (0, 0, 500)      # call of transact -> first change of the lines


def quintets(value, count):
    """Least significant quintet first. Negative values become two's complement."""
    return [(value >> (5 * i)) & 31 for i in range(count)]


def body(txn):
    kind = txn["kind"]
    if kind == "beacon":
        return quintets(txn["station"], 2)
    if kind == "sample":
        return [txn["channel"]] + quintets(txn["value"], 4)
    if kind == "series":
        out = [txn["channel"], len(txn["values"])]
        for v in txn["values"]:
            out += quintets(v, 2)
        return out
    return [len(txn["text"])] + [LETTERS.index(c) for c in txn["text"]]


def checksum(chars):
    s = 341
    for c in chars:
        y = (45 * (s ^ c) + 7) % 1024
        s = 32 * (y % 32) + y // 32
    return s


def frame(txn, tally):
    """Returns the position of every step, and the check."""
    chars = [TYPES[txn["kind"]], tally + 8 * txn["urgent"]] + body(txn)
    s = checksum(chars)
    chars += quintets(s, 2)
    p = 7                                       # opening step
    positions = [p]
    for c in chars:
        for digit in (c // 6, c % 6):
            p = (p + digit + 1) % 8
            positions.append(p)
    positions.append(0)                         # closing step
    return positions, s


def setup(d):
    for n in LINES + ("REQ",):
        d.drive(n, 0)
    d.mem["count"] = 0
    d.mem["ack"] = None


def transact(d, txn, k):
    positions, s = frame(txn, d.mem["count"] % 8)
    d.mem["count"] += 1

    # Ticks called "at" are ticks on the wires; a wire is driven OUT ticks before.
    lines_at = d.t + OUT + d.span(*START)
    req_at = lines_at + d.span(*SETUP)
    if d.mem["ack"] is not None:                # hold and recovery after the closing step of the last frame
        shift = max(0, d.mem["ack"] + HOLD[0] - lines_at, d.mem["ack"] + RECOVERY[0] - req_at)
        lines_at += shift
        req_at += shift

    steps = 0
    for i, p in enumerate(positions):
        yield from d.until(lines_at - OUT)
        for bit, n in enumerate(LINES):
            d.drive(n, (p >> bit) & 1)
        yield from d.until(req_at - OUT)
        req = 1 - i % 2                         # step 1 (i = 0) rises
        d.drive("REQ", req)
        yield from d.wait("ACK", req)           # no timeout
        steps += 1
        ack = d.t - SEEN                        # tick of the edge on the wire
        d.mem["ack"] = ack
        lines_at = ack + d.span(*HOLD)
        req_at = max(ack + d.span(*RECOVERY), lines_at + d.span(*SETUP))
    return {"steps": steps, "check": s}
