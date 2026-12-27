"""Quintflip probe, built from sheet.md alone. Interface: see softbench.py.

All times below are the ticks at which drive() is called. The wires follow exactly one tick later, every time,
so the distances between changes on the wires equal the distances between the calls.
"""

WIRES = ("L0", "L1", "L2", "L3", "L4")
TYPES = {"alive": 0, "reading": 1, "burst": 2, "event": 3}

# The sheet allows a start of up to 100,000 ticks. Using all of it for each exchange could exceed the bench's
# limit for the whole run, so only this much is used (see reader_notes.md).
START_MAX = 3000
PAUSE_MIN = 600


def setup(d):
    for n in WIRES:
        d.drive(n, 0)
    d.mem["frames"] = 0         # frames sent since setup
    d.mem["last_edge"] = None   # tick of the last edge of the previous frame


def _flips(nibble):
    """Mask of the wires that flip; bit b is wire Lb."""
    if bin(nibble).count("1") <= 2:
        return 0x10 | (~nibble & 0xF)
    return nibble


def _check(nibbles):
    reg = 0x6C3
    for nib in nibbles:
        for b in (3, 2, 1, 0):
            top = (reg >> 11 & 1) ^ (nib >> b & 1)
            reg = reg << 1 & 0xFFF
            if top:
                reg ^= 0x9A5
    return reg


def _body(txn):
    kind = txn["type"]
    if kind == "alive":
        return txn["uptime"].to_bytes(2, "big")
    if kind == "event":
        return bytes([txn["code"]]) + txn["time"].to_bytes(3, "big")
    head = bytes([txn["channel"] << 4 | txn["scale"] & 0xF])
    if kind == "reading":
        return head + txn["value"].to_bytes(2, "big", signed=True)
    return head + bytes([txn["interval"]]) + b"".join(s.to_bytes(2, "big", signed=True) for s in txn["samples"])


def _change(d, at, old, new):
    """Move the wires from level mask old to new. First edge at tick ``at``; returns the tick of the last edge."""
    moving = [i for i in range(5) if (old ^ new) >> i & 1]
    first = moving[d.span(0, 0, len(moving) - 1)]       # this wire defines the time of the change
    edges = sorted((at if i == first else at + d.span(0, 0, 8), i) for i in moving)
    for tick, i in edges:
        yield from d.until(tick)
        d.drive(WIRES[i], new >> i & 1)
    return edges[-1][0]


def transact(d, txn, k):
    count = d.mem["frames"]
    d.mem["frames"] = count + 1
    seq = 0 if count == 0 else (count - 1) % 7 + 1

    body = _body(txn)
    nibbles = [TYPES[txn["type"]], txn["urgent"] << 3 | seq, txn["probe"], len(body)]
    for byte in body:
        nibbles += [byte >> 4, byte & 0xF]
    check = _check(nibbles)
    nibbles += [check >> 8, check >> 4 & 0xF, check & 0xF]

    at = d.t + d.span(0, 0, START_MAX)
    if d.mem["last_edge"] is not None:
        at = max(at, d.mem["last_edge"] + PAUSE_MIN)

    levels = 0x1F
    last = yield from _change(d, at, 0, levels)
    at += d.span(160, 180, 200)
    for i, nib in enumerate(nibbles):
        if i:
            at += d.span(50, 60, 70)
        new = levels ^ _flips(nib)
        last = yield from _change(d, at, levels, new)
        levels = new

    at += d.span(150, 180, 210)
    if levels:
        last = yield from _change(d, at, levels, 0)
    d.mem["last_edge"] = last
    yield from d.until(max(at, last) + 2)               # the last edge is on the wire by now
    return {"seq": seq, "check": check}
