"""Castwalk device (pattern controller), built from sheet.md alone. Interface: see softbench.py."""

LANES = ("L0", "L1", "L2")
OPEN = {"knit": 5, "rack": 6, "halt": 7}
KNOT, TWIN, CLOSE = 5, 6, 7

# The bench shows an input edge to the device 3 ticks late, and an output appears on the wire 1 tick after
# drive(). Both are taken into account, so that the times on the wires are exactly those drawn by span().
SEE = 3
ACT = 1


# The sheet gives no maximum for these three; the third number is this device's own choice.
def hold_time(d):
    return d.span(20, 40, 80)


def setup_time(d):
    return d.span(40, 60, 120)


def pace_time(d):
    return d.span(60, 100, 200)


# ---- coding: every function returns a list of advances ----
def crumbs(value, count):
    """Exactly ``count`` crumbs, least significant first."""
    return [((value >> (2 * i)) & 3) + 1 for i in range(count)]


def number(value):
    """As few crumbs as possible; 0 is one crumb 0."""
    return crumbs(value, max(1, (value.bit_length() + 1) // 2))


def byte_list(values):
    """Returns (advances, number of twin steps)."""
    out, twins, before = [], 0, None
    for v in values:
        if v == before:
            out.append(TWIN)
            twins += 1
        else:
            out += crumbs(v, 4)
        before = v
    return out, twins


def encode(txn):
    """Returns (advances from open to close, number of twin steps)."""
    kind, twins = txn["kind"], 0
    if kind == "knit":
        needles, twins = byte_list(txn["needles"])
        fields = [crumbs(txn["yarn"], 1), number(txn["course"]), needles]
    elif kind == "rack":
        offset = txn["offset"]
        fields = [crumbs(1 if offset < 0 else 0, 1), number(abs(offset))]
    elif kind == "halt":
        fields = [crumbs(txn["reason"], 2), number(txn["wait"])]
    else:
        raise ValueError("unknown kind %r" % (kind,))
    advances = [OPEN[kind]]
    for i, field in enumerate(fields):
        if i:
            advances.append(KNOT)
        advances += field
    advances.append(CLOSE)
    return advances, twins


# ---- wires ----
def setup(d):
    for name in LANES + ("STEP",):
        d.drive(name, 0)
    d.mem.update(pos=0, step=0, took_at=None, lanes_at=None)


def set_lanes(d, pos):
    """Moves the lanes to ``pos``, not before the hold time after the last TOOK edge is over."""
    m = d.mem
    if pos == m["pos"]:
        return
    if m["took_at"] is not None:
        yield from d.until(m["took_at"] + hold_time(d) - ACT)
    for i, name in enumerate(LANES):
        d.drive(name, (pos >> i) & 1)
    m["pos"], m["lanes_at"] = pos, d.t + ACT


def move_step(d):
    """Inverts STEP once setup and pace allow it, then waits without time-out for TOOK to follow."""
    m = d.mem
    if m["lanes_at"] is not None:
        yield from d.until(m["lanes_at"] + setup_time(d) - ACT)
    if m["took_at"] is not None:
        yield from d.until(m["took_at"] + pace_time(d) - ACT)
    m["step"] ^= 1
    d.drive("STEP", m["step"])
    yield from d.wait("TOOK", m["step"])
    m["took_at"] = d.t - SEE


def transact(d, txn, k):
    advances, twins = encode(txn)
    for advance in advances:
        yield from set_lanes(d, (d.mem["pos"] + advance) % 8)
        yield from move_step(d)
    yield from set_lanes(d, 0)
    if d.mem["step"]:                       # odd count: home edge
        yield from move_step(d)
    yield from d.sleep(2 * ACT)             # the lanes are 0 on the wires, too, before the user hears of it
    return {"steps": len(advances), "twins": twins}
