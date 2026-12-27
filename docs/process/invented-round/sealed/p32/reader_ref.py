"""STILE collector (the device), built from sheet.md alone. Interface: see softbench.py.

All times are kept as they appear on the wires. The device sees an edge LAG ticks after it happened, and a level that
it drives is on the wire one tick after the call. Both are taken into account below.
"""

LAG = 3         # ticks from an edge on the wire to the moment the device sees it
OUT = 1         # ticks from d.drive() to the change on the wire


def setup(d):
    d.drive("GOT", 0)
    d.drive("SLIP", 0)
    d.drive("RDY", 0)
    d.mem["last"] = None        # (source, serial) of the latest message with a correct CHECK


def check_of(body):
    """Section 6. body: HEAD, SOURCE and LOAD."""
    s = sum(b * (7 * i + 4) for i, b in enumerate(body, 1)) + 211 * len(body)
    return 64006 - s % 64007


def value_of(kind, load):
    """Section 5, last column."""
    if kind == 0:
        return None
    if kind == 1:
        out = []
        for i in range(0, len(load) - 1, 2):
            n = load[i] | load[i + 1] << 8
            out.append(n - 65536 if n >= 32768 else n)
        return out
    if kind == 2:
        return "".join(chr(c) for c in load)
    if kind == 3:
        return [load[0] | load[1] << 8, load[2]]
    return list(load)


def lower_ready(d, tick):
    """Runs beside the steps, because T1 may be longer than several of them."""
    yield from d.until(tick)
    d.drive("RDY", 0)


def break_off(d):
    """Sections 7 and 8: the SLIP pulse, GOT back to 0 inside it, then wait for ASK = 0. SLIP is due now."""
    start = d.t
    d.drive("SLIP", 1)
    width = d.span(200, 300, 400)                       # T3
    if d.out["GOT"]:
        yield from d.until(start + d.span(0, width // 2, width))
        d.drive("GOT", 0)
    yield from d.until(start + width)
    d.drive("SLIP", 0)
    yield from d.sleep(OUT)                             # SLIP is low on the wire
    yield from d.wait("ASK", 0)                         # this edge is not a step: no answer on GOT


def finish(d, data):
    """The result of a complete message."""
    body, received = data[:-2], data[-2] | data[-1] << 8
    if len(data) < 4 or received != check_of(body):
        return {"status": "damaged", "bytes": len(data)}
    kind, serial, source = body[0] >> 5, body[0] & 31, body[1]
    status = "repeat" if d.mem.get("last") == (source, serial) else "ok"
    d.mem["last"] = (source, serial)
    return {"status": status, "kind": kind, "serial": serial, "source": source, "value": value_of(kind, body[2:])}


def transact(d, txn, k):
    patience = txn["patience"]
    data = []               # whole bytes received
    byte = 0                # the byte under way
    steps = 0               # steps acknowledged
    ended = False           # the byte with E = 1 has arrived

    d.drive("RDY", 1)
    seen = yield from d.edge("ASK", "rise")             # no limit for the first step
    d.spawn(lower_ready(d, seen - LAG + d.span(0, 100, 400) - OUT))     # T1

    while True:
        # A step: the lanes are stable from before the ASK edge until our GOT edge.
        ask = d.level("ASK")
        v = d.level("L0") | d.level("L1") << 1 | d.level("L2") << 2
        if not ask:
            v = 7 - v
        if not ended:                                   # otherwise it is the landing step: v is not looked at
            part = steps % 3
            if part == 0:
                byte = v
            elif part == 1:
                byte |= v << 3
            else:
                data.append(byte | (v & 3) << 6)
                ended = bool(v & 4)

        # The sheet sets no range for the answer. This one is our own pace, around the 50 ticks of section 11.
        yield from d.until(seen - LAG + d.span(LAG + OUT, 50, 150) - OUT)
        d.drive("GOT", ask)
        steps += 1

        if ended and not ask:                           # complete: GOT is back at 0
            yield from d.sleep(OUT)
            return finish(d, data)

        # d.t + OUT is the GOT edge on the wire, so a drive after exactly T2 ticks puts SLIP T2 after it.
        seen = yield from d.edge("ASK", "any", d.span(patience - 100, patience, patience + 200))        # T2
        if seen is None:
            yield from break_off(d)
            return {"status": "broken", "steps": steps}
