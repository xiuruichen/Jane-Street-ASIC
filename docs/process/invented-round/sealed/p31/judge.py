"""Test of a SKIVE receiver (see sheet.md). The peer is the transmitter on the shaft."""

WIRES = {"LINE": "in", "READY": "out"}
IDLE = {"LINE": 0}
READY = "READY"
MAX_TICKS = 900_000
TAIL = 3000

GRACE = 2
MARK = [1] * 5 + [0] * 2
EARLY = "exchange %d: transact returned before the message was over (LINE low for at least 560 ticks)"
KEYS = ("status", "unit", "kind", "serial", "values")
CASES = ("all", "wave", "alert", "rest", "kind", "misfit", "other", "alien", "check", "code", "length", "close")
MISFITS = ((1, 2), (1, 6), (2, 0), (2, 7), (3, 2), (3, 4), (4, 1), (4, 4))     # known kind, wrong length


# ---- the rules of the sheet ----
def rotl(x, r):
    return ((x << r) | (x >> (8 - r))) & 255


def check_bytes(site, data):
    p, q = site >> 8, site & 255
    for b in data:
        p = (rotl(p ^ b, 3) + q) & 255
        q = rotl(q ^ p, 1)
    return [p, q]


def encode(data):
    """Slots after the start mark, closing slot included."""
    slots, prev = [], 0
    for b in data:
        for h in (b >> 4, b & 15):
            d3, d2, d1, d0 = h >> 3 & 1, h >> 2 & 1, h >> 1 & 1, h & 1
            slots += [1 - prev, d3, d2, 1 - d2, d1, d0]
            prev = d0
    return slots + [1 - prev]


def signed(x):
    return x - 65536 if x >= 32768 else x


def result(status, unit=None, kind=None, serial=None, values=None):
    return {"status": status, "unit": unit, "kind": kind, "serial": serial, "values": values}


def decode(slots, txn):
    """What a correct device returns for these slots."""
    def at(i):
        return slots[i] if i < len(slots) else 0

    data, prev, i, need = [], 0, 0, 3
    while len(data) < need:
        byte = 0
        for _ in range(2):
            e, d3, d2, m, d1, d0 = (at(i + j) for j in range(6))
            if e == prev or m == d2:
                return result("broken")
            byte = byte << 4 | d3 << 3 | d2 << 2 | d1 << 1 | d0
            prev = d0
            i += 6
        data.append(byte)
        if len(data) == 3:
            if byte > 16:
                return result("length")
            need = 5 + byte
    if at(i) == prev:
        return result("broken")
    if data[-2:] != check_bytes(txn["site"], data[:-2]):
        return result("check")
    unit, kind, serial, n, body = data[0] >> 4, data[0] & 15, data[1], data[2], data[3:-2]
    if unit not in (txn["unit"], 15):
        return result("other", unit)
    if kind == 1 and n == 4:
        values = [body[0] | body[1] << 8, signed(body[2] | body[3] << 8)]
    elif kind == 2 and n >= 2 and n % 2 == 0:
        values = [signed(body[j] | body[j + 1] << 8) for j in range(0, n, 2)]
    elif kind == 3 and n == 3:
        values = [body[0], body[1] | body[2] << 8]
    elif kind == 4 and n == 0:
        values = []
    else:
        return result("unknown", unit, kind, serial, body)
    return result("good", unit, kind, serial, values)


# ---- the messages ----
def compose(rng, case, txn):
    """Slots of a message for this case."""
    def some(n):
        return [rng.randrange(256) for _ in range(n)]

    unit = txn["unit"]
    if case == "all":
        unit, kind, body = 15, 1, some(4)
    elif case == "alert":
        kind, body = 3, some(3)
    elif case == "rest":
        kind, body = 4, []
    elif case == "kind":                            # the longest payload, handed over whole
        kind, body = rng.choice([0] + list(range(5, 16))), some(16)
    elif case == "misfit":
        kind, n = rng.choice(MISFITS)
        body = some(n)
    elif case in ("alien", "check", "close"):       # for another unit and unknown as well
        kind, n = rng.choice(MISFITS + tuple((x, 5) for x in (0, 5, 6, 7, 9, 10, 12, 15)))
        body = some(n)
    elif case == "wave":
        kind, body = 2, some(2 * rng.randint(1, 8))
        body[1] |= 128                              # at least one negative sample
    elif case == "length":
        kind, body = 2, some(16)
    else:
        kind, body = 2, some(2 * rng.randint(2, 7))
    if case in ("other", "alien", "check", "close", "length"):     # damage must win over a foreign unit
        unit = rng.choice([u for u in range(15) if u != txn["unit"]])
    while True:
        data = [unit << 4 | kind, rng.randrange(256), len(body)] + body
        slots = encode(data + check_bytes(txn["site"], data))
        if case != "close" or slots[-1] == 1:       # "close" needs a closing slot that is missed when it is cut off
            break

    want = {"other": "other", "alien": "other", "kind": "unknown", "misfit": "unknown", "check": "check",
            "code": "broken", "length": "length", "close": "broken"}.get(case, "good")
    cut = case == "code" and rng.randrange(4) == 0  # now and then cut off in the middle instead of one wrong slot
    while True:
        sent = list(slots)
        if cut:
            sent = sent[:rng.randint(37, len(sent) - 13)]
        elif case == "code":
            sent[rng.randrange(len(sent))] ^= 1
        elif case in ("check", "close"):            # not in bytes 0 and 2: it must stay foreign and unknown
            sent[rng.choice(list(range(12, 24)) + list(range(36, len(sent) - 1)))] ^= 1
            if decode(sent, txn)["status"] != "check":
                continue
            if case == "close":
                sent.pop()                          # cut off just before the closing slot as well
        elif case == "length":
            for i in rng.choice([(35, 36), (34,), (31,), (28,), (25,)]):    # n = 17, 18, 24, 48 or 144
                sent[i] ^= 1                        # 17 also needs the E slot after it changed, to keep the code intact
        if decode(sent, txn)["status"] == want:
            return sent


def transactions(rng):
    units = rng.sample(range(15), len(CASES))
    return [{"unit": u, "site": rng.randrange(65536)} for u in units]


# ---- the other side of the wires ----
def transmitter(w, txns):
    cases = list(CASES)
    w.rng.shuffle(cases)
    if cases[-1] == "length":                       # something must follow it, to see that the device waits for its end
        cases[0], cases[-1] = cases[-1], cases[0]
    strays = [3, 2, 1, 1] + [0] * (len(txns) - 4)   # stray pulses before each message
    w.rng.shuffle(strays)
    for k, txn in enumerate(txns):
        slots = compose(w.rng, cases[k], txn)
        w.log["want"][k] = decode(slots, txn)
        yield from w.begun(k)
        yield from w.sleep(w.span(200, 1000, 4000) - 1)     # a driven level is on the wire one tick later
        for _ in range(strays[k]):
            w.drive("LINE", 1)
            yield from w.sleep(w.span(40, 100, 180))
            w.drive("LINE", 0)
            yield from w.sleep(w.span(600, 900, 2000))
        levels = MARK + slots + [0]
        slot = w.span(57, 60, 63)
        w.drive("LINE", 1)
        start = last = w.t + 1                      # tick at which the edge is on the wire
        w.log["mark"][k] = start
        for i in range(1, len(levels)):
            if levels[i] != levels[i - 1]:
                last = start + i * slot + w.span(-4, 0, 4)
                yield from w.until(last - 1)
                w.drive("LINE", levels[i])
                if i == 5:
                    w.add_peer(ready_deadline(w, k, last))
        w.log["over"][k] = last
        yield from w.until(last + 560 - GRACE - 1)
        if w.done >= k:
            w.fail(EARLY % k)


def ready_deadline(w, k, fall):
    yield from w.until(fall + 300 + GRACE + 1)
    if w.level("READY"):
        w.fail("exchange %d: READY is still high 300 ticks after the high part of the start mark ended" % k)


def ready_watch(w, txns):
    if w.level("READY"):
        w.fail("exchange 0: READY is high before the exchange was requested")
    for k in range(len(txns)):
        t = yield from w.edge("READY", "rise")
        if w.txn < k:
            w.fail("exchange %d: READY went high before exchange %d was requested" % (k - 1, k))
        if k:
            over = w.log["over"].get(k - 1)
            if over is None or t < over + 560 - GRACE:
                w.fail("exchange %d: READY went high for the next exchange before the message was over "
                       "(LINE low for at least 560 ticks)" % (k - 1))
        w.log["ready"][k] = t
        t = yield from w.edge("READY", "fall")
        mark = w.log["mark"].get(k)
        if mark is None:
            w.fail("exchange %d: READY went low before the start mark" % k)
        if t < mark + 200 - GRACE:
            w.fail("exchange %d: READY went low less than 200 ticks after the start mark rose" % k)
    yield from w.edge("READY", "rise")
    w.fail("exchange %d: READY went high again after the last exchange" % (len(txns) - 1))


def peers(w, txns):
    w.log.update(want={}, mark={}, over={}, ready={})
    return [ready_watch(w, txns), transmitter(w, txns)]


# ---- the verdict ----
def check(w, txns, replies):
    for k in range(len(txns)):
        if k not in w.log["ready"]:
            w.fail("exchange %d: READY never went high, so no message could be sent" % k)
        if k not in w.log["over"] or w.t < w.log["over"][k] + 560 - GRACE:
            w.fail(EARLY % k)
    if len(replies) != len(txns):
        w.fail("exchange %d: transact returned nothing" % len(replies))
    for k, got in enumerate(replies):
        want = w.log["want"][k]
        if not isinstance(got, dict) or set(got) != set(KEYS):
            w.fail("exchange %d: transact must return a dict with exactly the keys %s, but returned %r"
                   % (k, ", ".join(KEYS), got))
        for key in KEYS:
            if got[key] != want[key]:
                w.fail("exchange %d: %s must be %r for this message (status %r), but the device returned %r"
                       % (k, key, want[key], want["status"], got[key]))
