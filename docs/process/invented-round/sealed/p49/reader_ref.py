"""SEPTAL device, built from sheet.md alone. Places where the sheet had to be interpreted: see reader_notes.md."""

LAG = 3                 # the device sees a wire this many ticks late (softbench.py)
KIND_NAMES = ("SAMPLES", "NOTE", "STAMP")
HEAD, SERIAL, BODY, SEAL_A, SEAL_B, REST = 1, 2, 3, 4, 5, 7

# The sheet allows 100,000 ticks per acknowledgement, but only 1,200,000 for the whole run. So one step per run
# uses the whole range, and all others a short part of it.
ACK_MAX = 100_000
ACK_MAX_USUAL = 300
LONG_STEP = (1, 5)      # (exchange, step) that uses the whole range


def seal(data):
    r = 0x4C21
    for byte in data:
        for i in range(8):                              # least significant bit first
            t = (r >> 15) ^ ((byte >> i) & 1)
            r = (r << 1) & 0xFFFF
            if t:
                r ^= 0x9A6B
    return r


def setup(d):
    d.drive("GOT", 0)
    d.drive("RDY", 0)


def lower_ready(d, asked):
    """RDY falls at most 400 ticks after the first ASK change, independently of GOT."""
    # A new drive is on the wire one tick later. 5 ticks is the quickest that a spawned process can manage.
    yield from d.until(asked + d.span(5, 100, 400) - 1)
    d.drive("RDY", 0)


def get_group(d, k, state):
    """Receives four steps. Returns (mark, byte)."""
    value = 0
    for level in (1, 0, 1, 0):
        yield from d.wait("ASK", level)                 # no timeout: the peer may pause as long as it likes
        asked = d.t - LAG                               # when ASK changed on the wire
        posture = d.level("L0") + 2 * d.level("L1") + 4 * d.level("L2")
        if state["step"] == 0:
            d.spawn(lower_ready(d, asked))
        value = 7 * value + (posture - state["posture"] - 1) % 8
        state["posture"] = posture

        longest = ACK_MAX if (k, state["step"]) == LONG_STEP else ACK_MAX_USUAL
        yield from d.until(asked + d.span(LAG + 1, 60, longest) - 1)
        d.drive("GOT", level)
        state["step"] += 1
    return value >> 8, value & 0xFF


def number(data):
    return int.from_bytes(bytes(data), "big")


def signed16(data):
    v = number(data)
    return v - 0x10000 if v & 0x8000 else v


def transact(d, txn, k):
    yield from d.sleep(d.span(1, 200, 2000))            # loading the values; the sheet sets no limit
    state = {"posture": 0, "step": 0}
    d.drive("RDY", 1)

    head = serial = high = low = 0
    body = []
    while True:
        mark, byte = yield from get_group(d, k, state)
        if mark == HEAD:
            head = byte
        elif mark == SERIAL:
            serial = byte
        elif mark == BODY:
            body.append(byte)
        elif mark == SEAL_A:
            high = byte
        elif mark == SEAL_B:
            low = byte
            break
        # REST: acknowledged, otherwise ignored
    yield from d.sleep(2)                               # let the last GOT change reach the wire before returning

    bay, kind = head >> 4, head & 15
    if bay not in (0, txn["bay"]):
        return None

    out = {"kind": KIND_NAMES[kind], "bay": bay, "serial": serial}
    if kind == 0:
        out["channel"] = body[0]
        out["values"] = [signed16(body[i:i + 2]) for i in range(1, len(body), 2)]
    elif kind == 1:
        out["text"] = "".join(map(chr, body))
    else:
        out["seconds"] = number(body[:4])
        out["parts"] = body[4]
    out["seal"] = 256 * high + low
    out["calc"] = seal([head, serial] + body)           # reported only, never judged
    return out
