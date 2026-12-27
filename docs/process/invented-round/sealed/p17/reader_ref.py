"""SLUICE head (four-gate valve head), built from sheet.md alone.

All instants below are ticks at which an edge is on the wire. The bench shows an input edge to the device LAG ticks
late, and a level that the device drives at tick t is on the wire at t + 1. Both delays are compensated here, so that
the spans of the sheet hold between edges on the wires.
"""

LAG = 3         # an input edge is seen this many ticks after it happened
OUT = 1         # a driven level is on the wire this many ticks later

LOOK, NUDGE, FAN, SHUT = 1, 2, 4, 7
DONE, DAMAGED, UNKNOWN, MISFIT, RANGE, LOCKED = 0, 1, 2, 3, 4, 5


# ---- bits ----
def to_bits(value, width):
    return [(value >> i) & 1 for i in range(width - 1, -1, -1)]


def to_int(bits):
    out = 0
    for b in bits:
        out = out << 1 | b
    return out


def check_bits(body, reply):
    """A0..A4 B0..B6. Request: A groups odd, B groups even. Reply: A groups even, B groups odd."""
    a_odd, b_odd = (0, 1) if reply else (1, 0)
    return ([(sum(body[j::5]) + a_odd) % 2 for j in range(5)] +
            [(sum(body[j::7]) + b_odd) % 2 for j in range(7)])


# ---- section 6 ----
def decide(bits, gates, locks, flow):
    """Returns (code, kind, tag, hush, reply payload bits, new gates). kind, tag and hush are None with code 1."""
    n = len(bits)
    body = bits[:-12]
    if n < 22 or check_bits(body, False) != bits[-12:]:
        return DAMAGED, None, None, None, to_bits(n & 255, 8), gates

    kind, hush, gate, tag = to_int(body[0:3]), body[3], to_int(body[4:6]), to_int(body[6:10])
    payload = body[10:]

    def refuse(code, detail):
        return code, kind, tag, hush, to_bits(detail & 255, 8), gates

    if kind not in (LOOK, NUDGE, FAN, SHUT):
        return refuse(UNKNOWN, kind)

    if kind == FAN:
        fits = n >= 26 and n == 26 + 8 * sum(payload[:4])
    else:
        fits = n == (30 if kind == NUDGE else 22)
    if not fits:
        return refuse(MISFIT, n)

    new = list(gates)
    if kind == LOOK:
        return DONE, kind, tag, hush, to_bits(gates[gate], 8) + to_bits(flow, 12), new

    if kind == NUDGE:
        raw = to_int(payload)
        after = gates[gate] + (raw - 256 if raw > 127 else raw)
        if not 0 <= after <= 100:
            return refuse(RANGE, raw)
        if locks >> gate & 1:
            return refuse(LOCKED, locks)
        new[gate] = after
        return DONE, kind, tag, hush, to_bits(gates[gate], 8) + to_bits(after, 8), new

    if kind == FAN:
        mask = to_int(payload[:4])
        if mask == 0:
            return refuse(RANGE, 0)
        amounts = [to_int(payload[i:i + 8]) for i in range(4, len(payload), 8)]
        for amount in amounts:
            if amount > 100:
                return refuse(RANGE, amount)
        if mask & locks:
            return refuse(LOCKED, locks)
        for g, amount in zip([g for g in range(4) if mask >> g & 1], amounts):
            new[g] = amount
    else:   # SHUT
        new = [v if locks >> g & 1 else 0 for g, v in enumerate(gates)]

    changed = sum(1 << g for g in range(4) if new[g] != gates[g])
    return DONE, kind, tag, hush, to_bits(changed, 4) + to_bits(sum(new), 12), new


# ---- wires ----
def put(d, tick, **levels):
    """Make these levels appear on the wires at this tick (or as soon as possible, if it is too late for that)."""
    yield from d.until(tick - OUT)
    for name, level in levels.items():
        d.drive(name, level)


def note_call_fall(d, seen):
    seen.append((yield from d.edge("CALL", "fall")) - LAG)


def setup(d):
    for name in ("RDY", "TICK", "BACK", "SAY"):
        d.drive(name, 0)
    d.mem["gates"] = [0, 0, 0, 0]


def transact(d, txn, k):
    locks, flow = txn["locks"], txn["flow"]

    # Ready and call
    d.drive("RDY", 1)
    called = (yield from d.wait("CALL", 1)) - LAG
    # R and S overlap in any order, so RDY falls beside the clock. R below about 5 is unreachable: then at once.
    d.spawn(put(d, called + d.span(0, 100, 300), RDY=0))
    call_fell = []
    d.spawn(note_call_fall(d, call_fell))

    # Request: N + 1 pulses, wires examined at the fall of each
    bits = []
    rise = called + d.span(40, 80, 150)
    while True:
        yield from put(d, rise, TICK=1)
        fall = rise + d.span(30, 40, 60)
        yield from put(d, fall, TICK=0)
        if not d.level("CALL"):
            break
        bits.append(d.level("ASK"))
        rise = fall + d.span(30, 40, 60)

    # Decision
    code, kind, tag, hush, payload, gates = decide(bits, d.mem["gates"], locks, flow)
    d.mem["gates"] = gates

    # Reply; hush is None (so it is answered) when the request was damaged
    if not hush:
        body = to_bits(code, 3) + to_bits(tag or 0, 4) + payload
        reply = body + check_bits(body, True)
        back = call_fell[0] + d.span(60, 110, 150)      # D counts from the fall of CALL, not of TICK
        yield from put(d, back, BACK=1, SAY=reply[0])
        rise = back + d.span(30, 40, 60)
        for i in range(len(reply)):
            yield from put(d, rise, TICK=1)
            fall = rise + d.span(30, 40, 60)
            if i + 1 < len(reply):
                yield from put(d, fall, TICK=0, SAY=reply[i + 1])
                rise = fall + d.span(30, 40, 60)
            else:
                yield from put(d, fall, TICK=0)
        yield from put(d, fall + d.span(20, 40, 60), BACK=0, SAY=0)

    yield from d.sleep(OUT + 1)     # let the last edge reach the wire: only then is the exchange over
    return {"code": code, "bits": len(bits), "kind": kind, "tag": tag, "hush": hush, "gates": list(gates)}
