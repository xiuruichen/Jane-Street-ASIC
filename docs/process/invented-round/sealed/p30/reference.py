"""A correct DRAWBRIDGE device, with planted faults."""

FAULTS = {
    "wrong_check": "diagonal bits",             # a diagonal bit is inverted
    "late_reply": "no reaction within 480",     # reacts to answers after the deadline
    "slow_data": "outside the 36 ticks",        # bits come too late after the BEAT rise
    "lsb_first": "row 0",                       # rows are sent least significant bit first
    "skip_last": "never started",               # the last exchange is left out
    "answers_refusal": "must not be answered",  # sends a verdict on a refusal
    "answers_stray": "must not be answered",    # does not look at the tag
    "wrong_value": "returned value",            # returns a wrong value
    "no_diagonals": "damaged answer",           # does not check the diagonal bits
    "late_release": "not let go",               # holds LINE too long
    "early_silence": "too early",               # gives up too soon when the peer is silent
    "takes_too_much": "row 0 (code)",           # takes an offer above the amount
    "waits_forever": "within 3400 ticks",       # does not notice silence while it sends
    "holds_line": "was not let go together",    # ends a silent exchange but goes on driving LINE
    "forgets_damage": "returned damaged",       # reports no damaged answer when silence follows it
    "forgets_strays": "returned strays",        # does not count stray answers
    "refusal_first": "must not be answered",    # looks for REFUSE before it compares the tag
    "unknown_is_offer": "must not be answered", # in a draw, takes an unknown kind for an offer
    "trusts_repeat": "must not be answered",    # does not compare the tag after its AGAIN
}

LAG = 3             # the device sees an edge this many ticks after it happened
LAST = 11           # number of the last exchange


def setup(d):
    d.drive("ASK", 0)
    d.release("LINE")


def grid_of(rows):
    return [[r >> 3 & 1, r >> 2 & 1, r >> 1 & 1, r & 1] for r in rows]


def diagonals(grid):
    out = [0, 0, 0, 0]
    for i, row in enumerate(grid):
        for j in range(4):
            out[j] ^= row[(i + j) % 4]
    return out


def encode(d, rows):
    grid = grid_of(rows)
    grid.append(diagonals(grid))
    if d.fault == "wrong_check":
        grid[-1][0] ^= 1
    bits, stair = [], 0
    for row in grid:
        stair ^= row[0] ^ row[1] ^ row[2] ^ row[3]
        bits += (row[::-1] if d.fault == "lsb_first" else row) + [stair]
    return bits


def decode(d, bits):
    """The data rows of an answer as numbers, or None if it is damaged."""
    grid = [bits[n:n + 4] for n in range(0, 35, 5)]
    stair = 1
    for i, row in enumerate(grid):
        stair ^= row[0] ^ row[1] ^ row[2] ^ row[3]
        if stair != bits[5 * i + 4]:
            return None
    if diagonals(grid[:6]) != grid[6] and d.fault != "no_diagonals":
        return None
    return [r[0] << 3 | r[1] << 2 | r[2] << 1 | r[3] for r in grid[:6]]


def beat(d, which, since, sending=False):
    """Waits for a BEAT edge. Returns the tick at which it happened, or None when the silence is too long."""
    limit = 2300 if d.fault == "early_silence" else d.span(2800, 3000, 3400)
    if sending and d.fault == "waits_forever":
        limit = 1_000_000
    t = yield from d.edge("BEAT", which, since + limit - 1 - d.t)
    return None if t is None else t - LAG


def send(d, rows, claim_at):
    """Claims LINE at a tick and sends a message. Returns the tick of the last BEAT fall, or None on silence."""
    yield from d.until(claim_at - 1)
    d.drive("LINE", 0)
    last = d.t + 1
    for bit in encode(d, rows):
        rise = yield from beat(d, "rise", last, True)
        if rise is None:
            return None
        yield from d.until(rise - 1 + (46 if d.fault == "slow_data" else d.span(4, 16, 36)))
        d.drive("LINE", bit)
        last = yield from beat(d, "fall", rise, True)
        if last is None:
            return None
    yield from d.until(last - 1 + (150 if d.fault == "late_release" else d.span(10, 30, 60)))
    d.release("LINE")
    return last


def receive(d, last):
    """Takes the 35 bits of an answer. Returns them and the last BEAT fall, or None and None on silence."""
    bits = []
    for _ in range(35):
        rise = yield from beat(d, "rise", last)
        if rise is None:
            return None, None
        last = yield from beat(d, "fall", rise)
        if last is None:
            return None, None
        bits.append(d.level("LINE"))
    return bits, last


def transact(d, txn, k):
    damaged = strays = 0

    def result(status, value=None, note=None):
        if d.fault == "wrong_value" and value is not None:
            value ^= 1
        return {"status": status, "value": value, "note": note,
                "damaged": 0 if d.fault == "forgets_damage" and status == "silent" else damaged,
                "strays": 0 if d.fault == "forgets_strays" else strays}

    def silent():
        if d.fault != "holds_line":
            d.release("LINE")
        d.drive("ASK", 0)
        return result("silent")

    if d.fault == "skip_last" and k == LAST:
        yield from d.sleep(500)
        return result("silent")

    draw, tag = txn["kind"] == "draw", txn["tag"]
    amount = txn["amount"]
    rows = [0xD if draw else 0x3, txn["slot"], tag]
    if draw:
        rows += [amount >> 8, amount >> 4 & 15, amount & 15]
    d.drive("ASK", 1)
    last = yield from send(d, rows, d.t + 1 + d.span(20, 40, 60))
    if last is None:
        return silent()

    while True:
        bits, last = yield from receive(d, last)
        if bits is None:
            return silent()
        react = last + (600 if d.fault == "late_reply" else d.span(120, 240, 480))
        answer = decode(d, bits)
        value = note = None
        if answer is None:
            damaged += 1
            status = "damaged"
            verdict = [0xE if damaged == 1 else 0x1, tag, damaged]
        else:
            kind, atag, a, b, c, note = answer
            value = a << 8 | b << 4 | c
            verdict = None
            if d.fault == "unknown_is_offer" and draw and kind not in (0x9, 0xC):
                kind = 0x6
            blind = (d.fault == "answers_stray" or d.fault == "refusal_first" and kind == 0xC
                     or d.fault == "trusts_repeat" and damaged > 0)
            if atag != tag and not blind:
                status = "stray"
            elif kind == 0xC:
                status = "refused"
                if d.fault == "answers_refusal":
                    verdict = [0x5, tag, a ^ b ^ c]
            elif kind == 0x9 and not draw:
                status = "level"
            elif kind == 0x6 and draw:
                fits = txn["least"] <= value and (value <= amount or d.fault == "takes_too_much")
                status = "taken" if fits else "left"
                verdict = [0xA if fits else 0x5, tag, a ^ b ^ c]
            else:
                status = "stray"
            if status == "stray":
                strays += 1
                continue

        if verdict is None:
            yield from d.until(react - 1)
            d.drive("ASK", 0)
        else:
            last = yield from send(d, verdict, react)
            if last is None:
                return silent()
            if verdict[0] == 0xE:
                continue
            yield from d.until(last - 1 + d.span(100, 240, 480))
            d.drive("ASK", 0)
        yield from d.sleep(10)
        return result(status, value, note)
