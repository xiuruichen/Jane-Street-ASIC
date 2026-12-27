"""DRAWBRIDGE device (dispenser), built from sheet.md alone.

Tick bookkeeping: all times below are ticks at which something is visible on the wire.
  - an input edge at tick E is seen by the device at E + LAG
  - a level driven at tick t is on the wire from t + 1 on
"""

LAG = 3

DRAW, PEEK = 0xD, 0x3
OFFER, LEVEL, REFUSE = 0x6, 0x9, 0xC
TAKE, LEAVE, AGAIN, DROP = 0xA, 0x5, 0xE, 0x1

ANSWER_ROWS = 7                     # 6 data rows and the closing row


class Silent(Exception):
    """The peer fell silent. ASK is already low and LINE released."""


# ---- section 4: check rule ----
def diagonals(rows):
    """The four diagonal bits of a list of data rows (each row a list of 4 bits)."""
    out = [0, 0, 0, 0]
    for i, row in enumerate(rows):
        for j in range(4):
            out[j] ^= row[(i + j) % 4]
    return out


def encode(nibbles, start=0):
    """All bits of a message in the order sent."""
    rows = [[(n >> (3 - c)) & 1 for c in range(4)] for n in nibbles]
    rows.append(diagonals(rows))
    bits, stair = [], start
    for row in rows:
        stair ^= row[0] ^ row[1] ^ row[2] ^ row[3]
        bits += row + [stair]
    return bits


def decode(bits, start=1):
    """The data nibbles of a message, or None if it is damaged."""
    nibbles = []
    for i in range(0, len(bits) - 5, 5):
        a, b, c, d = bits[i:i + 4]
        nibbles.append(a << 3 | b << 2 | c << 1 | d)
    return nibbles if encode(nibbles, start) == bits else None


# ---- wires ----
def fall_ask(d, tick):
    """Let ASK fall at this tick and wait until it has fallen."""
    yield from d.until(tick - 1)
    d.drive("ASK", 0)
    yield from d.sleep(1 + LAG)


def beat(d, st, which, driving):
    """Wait for the next BEAT edge and return its tick. Ends the exchange if the peer is silent (section 7)."""
    end = st["last"] + d.span(2800, 3000, 3400)                 # T6
    early = d.span(0, 30, 60) if driving else 0                 # LINE may be let go up to 60 ticks before ASK
    seen = yield from d.edge("BEAT", which, end - early - 1 - d.t)
    if seen is None:
        if driving:
            d.release("LINE")
        yield from fall_ask(d, end)
        raise Silent
    st["last"] = seen - LAG
    return st["last"]


def send(d, st, nibbles, claim_at):
    """Claim LINE at a tick, send a message, stop driving. Returns the tick of the last BEAT fall."""
    yield from d.until(claim_at - 1)
    d.drive("LINE", 0)
    st["last"] = d.t + 1
    fell = None
    for bit in encode(nibbles):
        rose = yield from beat(d, st, "rise", True)
        yield from d.until(rose + d.span(0, 16, 36) - 1)        # T2
        d.drive("LINE", bit)
        fell = yield from beat(d, st, "fall", True)
    yield from d.until(fell + d.span(10, 30, 60) - 1)           # T3
    d.release("LINE")
    return fell


def receive(d, st):
    """Take the 35 bits of an answer. Returns (tick of the last BEAT fall, nibbles or None)."""
    bits, fell = [], None
    for _ in range(5 * ANSWER_ROWS):
        yield from beat(d, st, "rise", False)
        fell = yield from beat(d, st, "fall", False)
        bits.append(d.level("LINE"))
    return fell, decode(bits)


# ---- the exchange ----
def setup(d):
    d.drive("ASK", 0)
    d.release("LINE")


def exchange(d, txn, st):
    """Section 6. Returns (status, value, note)."""
    draw = txn["kind"] == "draw"
    slot, tag, amount, least = txn["slot"], txn["tag"], txn["amount"], txn["least"]

    d.drive("ASK", 1)
    st["last"] = d.t + 1
    if draw:
        request = [DRAW, slot, tag, amount >> 8 & 15, amount >> 4 & 15, amount & 15]
    else:
        request = [PEEK, slot, tag]
    yield from send(d, st, request, st["last"] + d.span(20, 40, 60))        # T1

    while True:
        fell, answer = yield from receive(d, st)
        if answer is None:
            st["damaged"] += 1
            react = fell + d.span(120, 240, 480)                            # T4
            if st["damaged"] == 2:
                fell = yield from send(d, st, [DROP, tag, 2], react)
                yield from fall_ask(d, fell + d.span(100, 240, 480))        # T5
                return "damaged", None, None
            yield from send(d, st, [AGAIN, tag, 1], react)
        elif answer[1] != tag or answer[0] not in (REFUSE, OFFER if draw else LEVEL):
            st["strays"] += 1               # meant for somebody else: no reaction, wait for the next answer (P7)
        else:
            break

    kind, _, v2, v1, v0, note = answer
    value = v2 << 8 | v1 << 4 | v0
    react = fell + d.span(120, 240, 480)                                    # T4

    if kind == REFUSE:
        yield from fall_ask(d, react)
        return "refused", value, note
    if kind == LEVEL:
        yield from fall_ask(d, react)
        return "level", value, note

    take = least <= value <= amount
    fell = yield from send(d, st, [TAKE if take else LEAVE, tag, v2 ^ v1 ^ v0], react)
    yield from fall_ask(d, fell + d.span(100, 240, 480))                    # T5
    return "taken" if take else "left", value, note


def transact(d, txn, k):
    st = {"last": d.t, "damaged": 0, "strays": 0}       # last: the tick from which silence is counted
    try:
        status, value, note = yield from exchange(d, txn, st)
    except Silent:
        status, value, note = "silent", None, None
    return {"status": status, "value": value, "note": note, "damaged": st["damaged"], "strays": st["strays"]}
