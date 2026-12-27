"""QUINTRA bay, built from sheet.md alone.

Tick bookkeeping: what the device drives at tick x is on the wire at x + 1, and it sees a wire edge of tick T at T + 3.
All variables called ``*_rise`` hold ticks as they are on the wire.
"""

UP = ("U0", "U1", "U2", "U3", "U4")
DOWN = ("D0", "D1", "D2", "D3", "D4")
MASKS = (7, 11, 13, 14, 15, 19, 21, 22, 23, 25, 26, 27, 28, 29, 30, 31)
NIBBLE = {m: n for n, m in enumerate(MASKS)}
LENGTH = {6: 24, 9: 13}         # symbols with check, by the first nibble of the pack's message

SEE = 3                         # wire edge -> the device sees it
ACT = 1                         # the device drives -> the wire changes
SETTLE = 20                     # first edge seen -> lanes sampled (skew is at most 6, the next event at least 60 away)

KEYS = ("status", "asks", "bad", "charge", "volts", "limit", "temp", "grant", "why", "reason", "wait")


# ---- data ----
def nibbles(value, count):
    return [(value >> (4 * i)) & 15 for i in range(count)]


def number(nibs):
    return sum(n << (4 * i) for i, n in enumerate(nibs))


def check(nibs, p):
    q = 0x3C
    for n in nibs:
        x = p ^ q
        p = ((((x << 3) | (x >> 5)) & 255) + n) & 255
        q = (5 * q + p) & 255
    return nibbles(p, 2) + nibbles(q, 2)


def decode(masks):
    """Nibbles of the fields of a pack's message without the check, or None if the message is damaged."""
    nibs = [NIBBLE.get(m) for m in masks]
    if None in nibs or LENGTH.get(nibs[0]) != len(nibs):
        return None
    if check(nibs[:-4], 0xA5) != nibs[-4:]:
        return None
    return nibs[:-4]


# ---- wires ----
def send(d, start, fields):
    """Send a message; TIE is pulled at tick ``start``. Returns the tick at which TIE rises, after the relax."""
    yield from d.until(start)
    d.drive("TIE", 0)
    first = d.t + d.span(60, 90, 120)
    level = [0] * 5
    symbols = fields + check(fields, 0x5A)
    for i, n in enumerate(symbols):
        if i:
            first += d.span(64, 80, 96)
        lanes = [b for b in range(5) if MASKS[n] >> b & 1]
        lead = d.span(0, 0, len(lanes) - 1)             # this lane makes the first edge, the others follow
        plan = sorted((0 if j == lead else d.span(0, 2, 6), b) for j, b in enumerate(lanes))
        for offset, b in plan:
            yield from d.until(first + offset)
            level[b] ^= 1
            d.drive(UP[b], level[b])
    yield from d.until(first + d.span(60, 90, 120))
    d.release("TIE")
    released = d.t
    for offset, b in sorted((d.span(20, 50, 80), b) for b in range(5) if level[b]):
        yield from d.until(released + offset)
        d.drive(UP[b], 0)
    return released + ACT


def flinch(d, start):
    yield from d.until(start)
    d.drive("TIE", 0)
    yield from d.until(d.t + d.span(160, 200, 240))
    d.release("TIE")
    return d.t + ACT


def lanes_now(d):
    return sum(d.level(n) << b for b, n in enumerate(DOWN))


def receive(d, own_rise):
    """Wait for the pack. Returns (masks of all changes, tick of the rise of TIE), or None if nothing comes."""
    end = own_rise + d.span(2400, 3000, 5000) + SEE
    if (yield from d.edge("TIE", "fall", end - d.t)) is None:
        return None
    masks, old = [], lanes_now(d)
    while True:
        yield from d.change(DOWN + ("TIE",))
        if d.level("TIE"):
            return masks, d.t - SEE
        yield from d.sleep(SETTLE)
        new = lanes_now(d)
        masks.append(new ^ old)
        old = new
        if d.level("TIE"):                              # cannot happen while the pack keeps the tail time
            return masks, d.t - SEE


def react(d, rise):
    """Tick at which to pull TIE in reaction to the pack's rise of TIE."""
    return rise + d.span(120, 330, 540) - ACT


# ---- interface of the bench ----
def setup(d):
    for n in UP:
        d.drive(n, 0)
    d.release("TIE")


def transact(d, txn, k):
    reply = dict.fromkeys(KEYS)
    reply["asks"] = reply["bad"] = 0

    def ask(start):
        fields = ([1, reply["asks"]] + nibbles(txn["bay"], 2) + nibbles(txn["ticket"], 4) + nibbles(txn["want"], 3))
        reply["asks"] += 1
        return (yield from send(d, start, fields))

    rise = yield from ask(d.mem.get("free", 0))
    silent = False
    while True:
        got = yield from receive(d, rise)
        if got is None:
            reply["status"] = "silent"
            silent = True
            break
        masks, rise = got
        if not masks:                                   # a flinch
            if reply["asks"] == 2:
                reply["status"] = "unheard"
                break
            rise = yield from ask(react(d, rise))
            continue
        nibs = decode(masks)
        if nibs is None:
            reply["bad"] += 1
            if reply["bad"] == 2:
                reply["status"] = "damaged"
                break
            rise = yield from flinch(d, react(d, rise))
            continue

        offer = nibs[0] == 6
        ticket = number(nibs[3:7] if offer else nibs[2:6])
        if ticket != txn["ticket"]:
            reply["status"] = "stray"
        elif not offer:
            reply.update(status="refused", reason=nibs[1], wait=number(nibs[6:9]))
        else:
            volts, limit, temp = number(nibs[7:11]), number(nibs[11:14]), number(nibs[14:16])
            seal = nibs[16:20]
            if temp > 127:
                temp -= 256
            reply.update(charge=number(nibs[1:3]), volts=volts, limit=limit, temp=temp)
            why = (volts > txn["vmax"]) + 2 * (limit < txn["need"]) + 4 * (temp < 0 or temp > 45)
            if why:
                reply.update(status="passed", why=why)
                fields = [0xA] + seal + [why]
            else:
                grant = min(txn["want"], limit)
                reply.update(status="granted", grant=grant)
                fields = [0xC] + seal + nibbles(grant, 3)
            rise = yield from send(d, react(d, rise), fields)
        break

    # Earliest tick for the next ASK, and wait here until the last relax (at most 80) is certainly over.
    pause = d.span(2400, 3000, 5000) if silent else d.span(400, 450, 2000)
    d.mem["free"] = rise + pause - ACT
    yield from d.until(rise + 90)
    return reply
