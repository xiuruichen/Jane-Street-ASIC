"""HOPLINE device (the sending station), built from sheet.md alone. Section numbers refer to that sheet."""

TYPES = {"ALIVE": 0, "READING": 1, "ALARM": 2, "LABEL": 3}

# (min, nominal, max) in ticks, section 3; index 0 is the fast pace, 1 the slow one
OPENING = ((152, 160, 168), (312, 320, 328))
SHORT = ((52, 60, 68), (112, 120, 128))
LONG = ((92, 100, 108), (192, 200, 208))
CLOSING = ((152, 160, 168), (312, 320, 328))
COPY_PAUSE = (600, 800, 1000)
QUIET = 600

# Start: the sheet allows 0 to 100,000 ticks, in every exchange. A driven level shows on the wire one tick later,
# hence 99,999.
START = (0, 300, 99_999)


def setup(d):
    d.drive("P", 0)
    d.drive("Q", 0)
    d.mem["seq"] = 0
    d.mem["last"] = None        # tick at which the last closing edge was driven


def crc14(data):
    r = 0x1A5C
    for byte in data:
        for i in range(8):
            f = (r ^ (byte >> i)) & 1
            r >>= 1
            if f:
                r ^= 0x2D49
    return r


def pack_samples(samples):
    bits = 0
    for i, s in enumerate(samples):
        bits |= (s & 0xFFF) << (12 * i)
    return bits.to_bytes((3 * len(samples) + 1) // 2, "little")


def body_of(txn):
    kind = txn["type"]
    if kind == "ALIVE":
        return txn["supply"].to_bytes(2, "little") + bytes([txn["temp"] & 0xFF])
    if kind == "READING":
        samples = txn["samples"]
        return bytes([txn["channel"] | (len(samples) - 1) << 4]) + pack_samples(samples)
    if kind == "ALARM":
        return (bytes([txn["code"]]) + (txn["value"] & 0xFFFF).to_bytes(2, "little")
                + txn["age"].to_bytes(2, "little"))
    return txn["text"].encode("ascii")


def build(txn, seq, copy):
    """Returns (list of (hop, gap) steps, check value)."""
    body = body_of(txn)
    header = TYPES[txn["type"]] | copy << 2 | txn["slow"] << 3 | seq << 5
    data = bytes([header, len(body) | txn["station"] << 5]) + body
    check = crc14(data)
    steps = [(byte >> i & 1, byte >> (i + 1) & 1) for byte in data for i in (0, 2, 4, 6)]
    steps += [(check >> i & 1, check >> (i + 1) & 1) for i in range(0, 14, 2)]
    return steps, check


def send_frame(d, first, steps, slow):
    """Sends one frame whose first edge is driven at tick ``first``. Returns the tick of the closing edge."""
    level = {"P": 0, "Q": 0}

    def flip(line):
        level[line] ^= 1
        d.drive(line, level[line])

    # Ticks are absolute, so that no error adds up. Every edge appears one tick after its drive: gaps stay exact.
    t = first
    yield from d.until(t)
    flip("P")
    t += d.span(*OPENING[slow])
    yield from d.until(t)
    flip("Q")
    line = "Q"
    for hop, gap in steps:
        t += d.span(*(LONG if gap else SHORT)[slow])
        yield from d.until(t)
        if hop:
            line = "P" if line == "Q" else "Q"
        flip(line)
    t += d.span(*CLOSING[slow])
    yield from d.until(t)
    flip("P" if level["P"] else "Q")        # the only line that is still high
    return t


def transact(d, txn, k):
    seq, slow = d.mem["seq"], txn["slow"]
    d.mem["seq"] = (seq + 1) % 8

    first = d.t + d.span(*START)
    if d.mem["last"] is not None:
        first = max(first, d.mem["last"] + QUIET)

    steps, check = build(txn, seq, 0)
    last = yield from send_frame(d, first, steps, slow)
    if txn["type"] == "ALARM":
        steps, check = build(txn, seq, 1)
        last = yield from send_frame(d, last + d.span(*COPY_PAUSE), steps, slow)
    d.mem["last"] = last

    yield from d.sleep(5)                   # return only when the closing edge is on the wire
    return {"seq": seq, "check": check}
