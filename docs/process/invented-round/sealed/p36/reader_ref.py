"""PLAIT device (display), built from sheet.md alone. Section numbers refer to the sheet."""

LAG = 3             # the bench shows each wire to the device this many ticks late
OUT = 1             # a level driven at tick t is on the wire at t + 1
END_MIN = 400       # section 3, end of frame; also the earliest rise of RDY after the last falling edge
END_NOMINAL = 600
END_MAX = 3000      # the sheet gives no maximum; own choice, far inside the limit for the whole run

POSITION = {(0, 0): 0, (1, 0): 1, (1, 1): 2, (0, 1): 3}
KNOT = 0            # step 0; the steps 1, 2, 3 are the digits 0, 1, 2
ADD = (29, 101, 197)
ALLOWED_N = {0: (0,), 1: (3,), 2: (4,), 3: tuple(range(1, 9))}      # kinds 4 to 8: any n


def setup(d):
    d.drive("RDY", 0)


def number(digits):
    value = 0
    for t in digits:
        value = 3 * value + t
    return value


def checksum(digits):
    """Section 7."""
    u, v = 90, 195
    for t in digits:
        u = (u + ADD[t]) & 255
        v = (((v << 3) | (v >> 5)) & 255) ^ u
        u, v = v, u
    return u, v


def parse(steps):
    """Returns (kind, to, serial, body), or None for a damaged frame (section 8, rule 1)."""
    if len(steps) < 24:
        return None
    if steps[0] != KNOT or steps[-1] != KNOT or KNOT in steps[1:-1]:
        return None
    digits = [s - 1 for s in steps[1:-1]]
    kind, n = number(digits[0:2]), number(digits[2:4])
    to, serial = number(digits[4:7]), number(digits[7:10])
    if len(steps) != 24 + 6 * n:
        return None
    data = [number(digits[i:i + 6]) for i in range(10, len(digits), 6)]     # body, then U and V
    if max(data) > 255:
        return None
    if tuple(data[-2:]) != checksum(digits[:-12]):
        return None
    if kind in ALLOWED_N and n not in ALLOWED_N[kind]:
        return None
    return kind, to, serial, data[:-2]


def decide(steps, station):
    """Sections 8 and 9: what the user gets."""
    frame = parse(steps)
    if frame is None:
        return {"result": "damaged", "symbols": len(steps)}
    kind, to, serial, body = frame
    if to not in (0, station):
        return None
    if kind >= 4:
        return {"result": "unknown", "to": to, "serial": serial, "kind": kind}
    if kind == 0:
        return {"result": "alive", "to": to, "serial": serial}
    if kind == 1:
        load = body[0] | body[1] << 8
        if load >= 32768:
            load -= 65536
        return {"result": "load", "to": to, "serial": serial, "load": load, "sway": body[2]}
    if kind == 2:
        return {"result": "limit", "to": to, "serial": serial,
                "low": body[0] | body[1] << 8, "high": body[2] | body[3] << 8}
    return {"result": "note", "to": to, "serial": serial, "text": "".join(map(chr, body))}


def lower_ready(d, tick):
    yield from d.until(tick)
    d.drive("RDY", 0)


def transact(d, txn, k):
    station = txn["station"]
    end = d.span(END_MIN, END_NOMINAL, END_MAX)
    release = d.span(0, 60, 300)
    if "last_fall" in d.mem:
        yield from d.until(d.mem["last_fall"] + END_MIN)

    d.drive("RDY", 1)
    rise = yield from d.edge("CK", "rise")          # the sheet gives the device no time limit here
    # Beside the reception: RDY may fall several symbols after the first edge.
    d.spawn(lower_ready(d, rise - LAG + release - OUT))

    steps, before = [], 0                           # the previous position is 0 for every frame
    while rise is not None:
        now = POSITION[d.level("SA"), d.level("SB")]
        steps.append((now - before) % 4)
        before = now
        fall = (yield from d.edge("CK", "fall")) - LAG
        rise = yield from d.edge("CK", "rise", fall + LAG + end - d.t)
    d.mem["last_fall"] = fall
    return decide(steps, station)
