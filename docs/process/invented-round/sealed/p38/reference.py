"""A correct QUARTERDECK device, with planted faults."""

FAULTS = {
    "late_reply": "reply deadline",             # first pulse of the reply 700 ticks after HAIL fell
    "short_pulse": "BEAT was high",             # BEAT high for 40 ticks only
    "quarter_order": "reply field",             # numbers sent highest quarter first
    "ring_backwards": "reply field",            # reply walks the ring the wrong way round
    "floor_ignored": "reply field",             # grants the reserve too
    "quote_booked": "reply field LEFT",         # a quote reduces LEFT
    "note_answered": "must not be answered",    # replies to a NOTE
    "last_left_out": "never took place",        # does not carry out the last exchange
    "wrong_return": "transact returned",        # bytes of a NOTE returned in reverse order
    "ready_stuck": "RDY did not go low",        # RDY falls 500 ticks after HAIL rose
    "no_hold": "must be steady",                # DA, DB change right after the fall of BEAT
    "no_rest": "not back at 0",                 # DA, DB keep the last position after the reply
    "always_all": "reply field GRANT",          # MODE 1 and 3 grant V even if less was asked for
    "always_half": "reply field",               # MODE 2 grants half even if the whole is available
    "probe_too_long": "more pulses than the reply",     # PROBE with MODE 0 reports two rails
    "early_return": "before the exchange was over",     # returns while the reply is still being sent
}

LAG = 3
RING = ((0, 0), (1, 0), (1, 1), (0, 1))
EXCHANGES = 12


def setup(d):
    for name in ("RDY", "BEAT", "DA", "DB"):
        d.drive(name, 0)


def put(d, tick, **levels):
    """Make wires change at this tick (a level driven now is on the wire one tick later)."""
    yield from d.until(tick - 1)
    for name, level in levels.items():
        d.drive(name, level)


def number(qs):
    return sum(q << (2 * i) for i, q in enumerate(qs))


def quarters(d, value, n):
    out = [(value >> (2 * i)) & 3 for i in range(n)]
    return out[::-1] if d.fault == "quarter_order" else out


def receive(d, t):
    """Clock in one request; the first pulse rises at tick t."""
    qs, pos, need = [], 0, 3
    while len(qs) < need:
        yield from put(d, t, BEAT=1)
        t += 40 if d.fault == "short_pulse" else d.span(48, 60, 72)
        yield from put(d, t, BEAT=0)
        new = RING.index((d.level("PA"), d.level("PB")))
        qs.append((new - pos) % 4)
        pos = new
        t += d.span(48, 60, 120)
        if len(qs) == 3:
            need = {0: 9, 1: 3, 2: 3 + 8 * (qs[2] + 1), 3: 9}[qs[0]]
    return qs


def send(d, t, qs):
    """Send a reply; the first pulse rises at tick t."""
    pos, change = 0, t - d.span(12, 30, 40)
    for q in qs:
        pos = (pos - q if d.fault == "ring_backwards" else pos + q) % 4
        yield from put(d, change, DA=RING[pos][0], DB=RING[pos][1])
        yield from put(d, t, BEAT=1)
        t += d.span(48, 60, 72)
        yield from put(d, t, BEAT=0)
        low = d.span(48, 60, 120)
        change = t + (2 if d.fault == "no_hold" else d.span(12, low // 2, low - 12))
        end = t
        t += low
    if d.fault != "no_rest":
        yield from put(d, end + d.span(12, 30, 200), DA=0, DB=0)
    yield from d.sleep(4)


def transact(d, txn, k):
    if d.fault == "last_left_out" and k == EXCHANGES - 1:
        return None
    head, floor, cap = txn["headroom"], txn["floor"], txn["cap"]
    yield from d.sleep(d.span(800, 1500, 4000))         # the values arrive over the slow link
    d.drive("RDY", 1)
    hail = (yield from d.edge("HAIL", "rise")) - LAG
    d.spawn(put(d, hail + (500 if d.fault == "ready_stuck" else d.span(6, 100, 300)), RDY=0))
    qs = yield from receive(d, hail + d.span(120, 240, 600))
    end = (yield from d.wait("HAIL", 0)) - LAG

    kind, rail, mode = qs[:3]
    h = head[rail]
    if kind == 2:
        data = [number(qs[i:i + 4]) for i in range(3, len(qs), 4)]
        if d.fault == "note_answered":
            yield from send(d, end + d.span(60, 200, 480), [3])
        if d.fault == "wrong_return":
            data.reverse()
        yield from d.sleep(4)
        return {"kind": "NOTE", "rail": rail, "data": data}

    if kind == 1:
        reply = [3]
        for i in range(2 if d.fault == "probe_too_long" and mode == 0 else mode + 1):
            reply += quarters(d, head[(rail + i) % 4], 6)
        result = {"kind": "PROBE", "rail": rail, "count": mode + 1}
    elif kind == 3:
        amount = number(qs[3:])
        lead, left = (2, h + amount) if h + amount <= cap else (1, cap)
        reply = [lead] + quarters(d, left, 6)
        result = {"kind": "YIELD", "rail": rail, "mode": mode, "amount": amount, "lead": lead, "left": left}
    else:
        amount = number(qs[3:])
        v = h if d.fault == "floor_ignored" else max(0, h - floor)
        lead, grant = 0, 0
        if amount <= v:
            lead, grant = 2, amount
        elif mode in (1, 3):
            if v > 0:
                lead, grant = 1, v
        elif mode == 2 and 0 < amount // 2 <= v:
            lead, grant = 1, amount // 2
        if d.fault == "always_all" and mode in (1, 3) and v > 0:
            grant = v
        if d.fault == "always_half" and mode == 2 and amount <= v:
            lead, grant = 1, amount // 2
        left = h if mode == 3 and d.fault != "quote_booked" else h - grant
        reply = [lead] + quarters(d, grant, 6) + quarters(d, left, 6)
        result = {"kind": "ASK", "rail": rail, "mode": mode, "amount": amount,
                  "lead": lead, "grant": grant, "left": left}

    sending = send(d, end + (700 if d.fault == "late_reply" else d.span(60, 200, 480)), reply)
    if d.fault == "early_return":
        d.spawn(sending)
    else:
        yield from sending
    return result
