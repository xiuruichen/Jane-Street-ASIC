"""Judge for SLUICE. Plays the host and checks the head (the device)."""
from wires import Fail  # noqa: F401  (raised through w.fail)

WIRES = {"RDY": "out", "CALL": "in", "ASK": "in", "TICK": "out", "BACK": "out", "SAY": "out"}
IDLE = {"CALL": 0, "ASK": 0}
READY = "RDY"
MAX_TICKS = 1_200_000
TAIL = 3000

GRACE = 2
LOOK, NUDGE, FAN, SHUT = 1, 2, 4, 7
CASES = ("look", "nudge", "fan", "shut", "hush_ok", "hush_bad", "flip", "cut", "locked", "range", "unknown", "misfit")


# ---- coding ----
def field(value, n):
    return [(value >> (n - 1 - i)) & 1 for i in range(n)]


def number(bits):
    out = 0
    for b in bits:
        out = out * 2 + b
    return out


def combs(body, reply):
    a, b = [0] * 5, [0] * 7
    for i, x in enumerate(body):
        a[i % 5] ^= x
        b[i % 7] ^= x
    if reply:
        b = [x ^ 1 for x in b]
    else:
        a = [x ^ 1 for x in a]
    return a + b


def request(kind, hush, gate, tag, payload=()):
    body = field(kind, 3) + [hush] + field(gate, 2) + field(tag, 4) + list(payload)
    return body + combs(body, False)


def fan_payload(amounts):
    """amounts: dict gate -> amount"""
    out = field(sum(1 << g for g in amounts), 4)
    for g in sorted(amounts):
        out += field(amounts[g], 8)
    return out


def text(bits):
    return "".join(map(str, bits))


# the worked examples of the sheet
assert text(request(NUDGE, 0, 2, 9, field(-6 & 255, 8))) == "010010100111111010" + "01000" + "1101010"
assert text(combs([int(c) for c in "00010010010100000100010"], True)) == "01111" + "0101010"
assert text(combs([int(c) for c in "001000000001111"], True)) == "01011" + "0101000"


# ---- what the head must do ----
def evaluate(bits, gates, txn):
    """Returns the expected result of a request as a dict."""
    n, old, new = len(bits), list(gates), list(gates)
    body, chk = bits[:max(0, n - 12)], bits[max(0, n - 12):]

    def result(code, payload, damaged=False):
        kind, hush, tag = (None,) * 3 if damaged else (number(body[0:3]), body[3], number(body[6:10]))
        final = new if code == 0 else old
        reply = None
        if damaged or not hush:
            reply = field(code, 3) + field(tag or 0, 4) + payload
        return {"reply": reply, "gates": final,
                "ret": {"code": code, "bits": n, "kind": kind, "tag": tag, "hush": hush, "gates": list(final)}}

    if n < 22 or chk != combs(body, False):
        return result(1, field(n, 8), True)
    kind, gate, load = number(body[0:3]), number(body[4:6]), body[10:]
    if kind not in (LOOK, NUDGE, FAN, SHUT):
        return result(2, field(kind, 8))
    if kind == FAN:
        fits = len(load) >= 4 and len(load) == 4 + 8 * sum(load[:4])
    else:
        fits = len(load) == (8 if kind == NUDGE else 0)
    if not fits:
        return result(3, field(n, 8))
    if kind == LOOK:
        return result(0, field(old[gate], 8) + field(txn["flow"], 12))
    if kind == NUDGE:
        raw = number(load)
        value = old[gate] + (raw - 256 if raw > 127 else raw)
        if not 0 <= value <= 100:
            return result(4, field(raw, 8))
        if txn["locks"] >> gate & 1:
            return result(5, field(txn["locks"], 8))
        new[gate] = value
        return result(0, field(old[gate], 8) + field(value, 8))
    if kind == FAN:
        mask = number(load[:4])
        targets = [g for g in range(4) if mask >> g & 1]
        amounts = [number(load[4 + 8 * i:12 + 8 * i]) for i in range(len(targets))]
        if not targets:
            return result(4, field(0, 8))
        for a in amounts:
            if a > 100:
                return result(4, field(a, 8))
        if mask & txn["locks"]:
            return result(5, field(txn["locks"], 8))
        for g, a in zip(targets, amounts):
            new[g] = a
    else:
        for g in range(4):
            if not txn["locks"] >> g & 1:
                new[g] = 0
    changed = sum(1 << g for g in range(4) if new[g] != old[g])
    return result(0, field(changed, 4) + field(sum(new), 12))


# ---- what the host sends ----
def transactions(rng):
    free = rng.randrange(4)                 # one gate is never locked in this run
    others = [g for g in range(4) if g != free]
    out = []
    for _ in CASES:
        locked = rng.sample(others, rng.randint(1, 2))
        out.append({"locks": sum(1 << g for g in locked), "flow": rng.randint(0, 4095)})
    return out


def make(rng, case, gates, locks, free):
    """The bits of a request that shows the given case."""
    tag, any_gate = rng.randint(0, 15), rng.randrange(4)
    unlocked = [g for g in range(4) if not locks >> g & 1]
    locked = [g for g in range(4) if locks >> g & 1]
    step = lambda s: field(s & 255, 8)

    if case == "look":
        return request(LOOK, 0, any_gate, tag)
    if case == "nudge":                     # downwards: the step is negative
        g = rng.choice([g for g in unlocked if gates[g] > 0])
        return request(NUDGE, 0, g, tag, step(-rng.randint(1, max(1, gates[g] - 1))))
    if case == "fan":
        extra = [g for g in unlocked if g not in free and rng.random() < 0.7]
        return request(FAN, 0, 0, tag, fan_payload({g: rng.randint(20, 100) for g in free + extra}))
    if case == "shut":
        return request(SHUT, 0, 0, tag)
    if case == "hush_ok":
        g = rng.choice(unlocked)
        if gates[g] < 100 and rng.random() < 0.5:
            return request(NUDGE, 1, g, tag, step(rng.randint(1, 100 - gates[g])))
        return request(FAN, 1, 0, tag, fan_payload({g: rng.choice([a for a in range(5, 101) if a != gates[g]])}))
    if case in ("flip", "cut"):
        hush = 1 if case == "flip" else rng.randint(0, 1)
        while True:
            some = rng.sample(range(4), rng.randint(1, 3))
            good = request(FAN, hush, 0, tag, fan_payload({g: rng.randint(0, 100) for g in some}))
            if case == "cut":
                return good[:rng.randint(12, 21)]
            bad = list(good)
            for i in rng.sample([i for i in range(len(good)) if i != 3], rng.randint(1, 3)):
                bad[i] ^= 1
            if bad[-12:] != combs(bad[:-12], False):
                return bad

    hush = 0
    if case == "hush_bad":
        hush, case = 1, rng.choice(("locked", "range", "unknown", "misfit"))
    if case == "locked":
        g = rng.choice(locked)
        if rng.random() < 0.5:
            return request(NUDGE, hush, g, tag, step(rng.randint(-gates[g], 100 - gates[g])))
        some = {h: rng.randint(0, 100) for h in unlocked if rng.random() < 0.6}
        some[g] = rng.randint(0, 100)
        return request(FAN, hush, 0, tag, fan_payload(some))
    if case == "range":
        how = rng.randrange(4)
        if how == 0:
            return request(NUDGE, hush, any_gate, tag, step(rng.randint(101 - gates[any_gate], 127)))
        if how == 1:
            return request(NUDGE, hush, any_gate, tag, step(rng.randint(-128, -gates[any_gate] - 1)))
        if how == 2:
            return request(FAN, hush, 0, tag, field(0, 4))
        some = {g: rng.randint(0, 100) for g in rng.sample(range(4), rng.randint(1, 4))}
        for g in rng.sample(sorted(some), rng.randint(1, len(some))):
            some[g] = rng.randint(101, 255)
        return request(FAN, hush, 0, tag, fan_payload(some))
    if case == "unknown":
        load = [rng.randint(0, 1) for _ in range(8 * rng.randint(0, 3))]
        return request(rng.choice((0, 3, 5, 6)), hush, any_gate, tag, load)
    assert case == "misfit"
    how = rng.randrange(4)
    if how == 0:
        return request(rng.choice((LOOK, SHUT)), hush, any_gate, tag, field(rng.randint(0, 255), 8))
    if how == 1:
        return request(NUDGE, hush, any_gate, tag, field(rng.randint(0, 65535), 16) if rng.random() < 0.5 else [])
    if how == 2:
        return request(FAN, hush, 0, tag)
    load = fan_payload({g: rng.randint(0, 100) for g in rng.sample(range(4), rng.randint(1, 3))})
    return request(FAN, hush, 0, tag, load[:-8] if rng.random() < 0.5 else load + field(rng.randint(0, 100), 8))


def host(w, txns):
    order = list(CASES)
    w.rng.shuffle(order)
    trio = ("fan", "nudge", "shut")         # these three keep this order, so that each has something to work on
    for place, name in zip([i for i, c in enumerate(order) if c in trio], trio):
        order[place] = name
    all_locks = 0
    for txn in txns:
        all_locks |= txn["locks"]
    free = [g for g in range(4) if not all_locks >> g & 1]
    gates = [0] * 4
    recs = w.log["recs"]
    for k, txn in enumerate(txns):
        yield from w.begun(k)
        yield from w.sleep(w.span(60, 500, 3000))
        bits = make(w.rng, order[k], gates, txn["locks"], free)
        want = evaluate(bits, gates, txn)
        gates = list(want["gates"])
        w.drive("CALL", 1)
        rec = {"n": len(bits), "want": want, "call": w.t + 1, "end": None}
        recs.append(rec)
        for i in range(len(bits) + 1):
            t = yield from w.edge("TICK", "rise", 400)
            if t is None:
                w.fail("exchange %d: TICK did not rise for bit %d of the request (or its closing pulse) "
                       "within 400 ticks" % (k, i))
            yield from w.sleep(w.span(2, 6, 14) - 1)
            if i < len(bits):
                w.drive("ASK", bits[i])
            else:
                w.drive("CALL", 0)
                w.drive("ASK", 0)
        rec["end"] = w.t + 1
        if want["reply"] is not None:
            if (yield from w.wait("BACK", 1, 150 + GRACE + 2)) is None:
                w.fail("exchange %d: BACK did not rise within 150 ticks after CALL fell (time D)" % k)
            if (yield from w.wait("BACK", 0, 20000)) is None:
                w.fail("exchange %d: BACK did not fall at the end of the reply" % k)


def calls(w, txns):
    """Notes when transact was called for each exchange."""
    for k in range(len(txns)):
        while w.txn < k:
            yield from w.change("*")
        w.log["begun"].append(w.t)


def peers(w, txns):
    w.log["recs"], w.log["begun"] = [], []
    return [host(w, txns), calls(w, txns)]


# ---- checks after the run ----
def within(w, k, what, value, lo, hi):
    if not lo - GRACE <= value <= hi + GRACE:
        w.fail("exchange %d: %s %d ticks, allowed are %d to %d" % (k, what, value, lo, hi))


def pulses(w, k, part, edges):
    """edges: rise, fall, rise, fall, ..."""
    for i in range(1, len(edges)):
        long = edges[i][0] - edges[i - 1][0]
        if i % 2:
            within(w, k, "in the %s, pulse %d of TICK was high for" % (part, i // 2), long, 30, 60)
        else:
            within(w, k, "in the %s, TICK was low before pulse %d for" % (part, i // 2), long, 30, 60)


def check_wires(w, k, rec, stop):
    """Checks everything on TICK, BACK and SAY in exchange k. Returns the tick at which the exchange was over."""
    call, end, reply = rec["call"], rec["end"], rec["want"]["reply"]
    tick, back, say = (w.edges(n, call, stop) for n in ("TICK", "BACK", "SAY"))
    need = 2 * (rec["n"] + 1)
    if len(tick) < need or tick[0][1] != 1:
        w.fail("exchange %d: the request needs %d complete pulses of TICK" % (k, need // 2))
    within(w, k, "from the rise of CALL to the first rise of TICK it took", tick[0][0] - call, 40, 150)
    pulses(w, k, "request", tick[:need])
    rest = tick[need:]
    if reply is None:
        if back:
            w.fail("exchange %d: this request must not be answered, but BACK rose" % k)
        if rest:
            w.fail("exchange %d: TICK moved after the closing pulse of a request without reply" % k)
        if say:
            w.fail("exchange %d: SAY moved although there is no reply" % k)
        return tick[need - 1][0]

    if len(back) != 2:
        w.fail("exchange %d: BACK must rise and fall exactly once, but it had %d edges" % (k, len(back)))
    up, down = back[0][0], back[1][0]
    within(w, k, "from the fall of CALL to the rise of BACK (time D) it took", up - end, 60, 150)
    if not rest:
        w.fail("exchange %d: there were no TICK pulses in the reply" % k)
    if len(rest) % 2 or rest[0][0] < up or rest[-1][0] > down:
        w.fail("exchange %d: TICK moved between the request and the reply or after the reply" % k)
    within(w, k, "from the rise of BACK to the first rise of TICK it took", rest[0][0] - up, 30, 60)
    pulses(w, k, "reply", rest)
    within(w, k, "from the last fall of TICK to the fall of BACK it took", down - rest[-1][0], 20, 60)
    for t, _ in say:
        if t < up - GRACE or t > down + GRACE:
            w.fail("exchange %d: SAY moved while BACK was low" % k)
    if w.level_at("SAY", down + GRACE):
        w.fail("exchange %d: SAY was not 0 after BACK fell" % k)
    rises = [t for t, v in rest if v]
    for i, r in enumerate(rises):
        for t, _ in say:
            if r - 14 + GRACE < t < r + 20 - GRACE:
                w.fail("exchange %d: SAY changed %d ticks from the rise of TICK for reply bit %d; it must be steady "
                       "from 14 before to 20 after" % (k, t - r, i))
    check_reply(w, k, [w.level_at("SAY", r) for r in rises], reply)
    return down


def check_reply(w, k, got, body):
    size = len(body) + 12
    if len(got) >= 3 and got[:3] != body[:3]:
        w.fail("exchange %d: the reply has code %d instead of %d" % (k, number(got[:3]), number(body[:3])))
    if len(got) != size:
        w.fail("exchange %d: the reply has %d bits instead of %d" % (k, len(got), size))
    if got[-12:] != combs(got[:-12], True):
        w.fail("exchange %d: the check bits of the reply are %s, but its body needs %s"
               % (k, text(got[-12:]), text(combs(got[:-12], True))))
    if got[3:7] != body[3:7]:
        w.fail("exchange %d: the reply has tag %d instead of %d" % (k, number(got[3:7]), number(body[3:7])))
    if got[7:-12] != body[7:]:
        w.fail("exchange %d: the payload of the reply is %s instead of %s" % (k, text(got[7:-12]), text(body[7:])))


def check_return(w, k, got, want):
    if not isinstance(got, dict) or set(got) != set(want):
        w.fail("exchange %d: transact must return a dict with the keys %s" % (k, ", ".join(want)))
    for key, value in want.items():
        if got[key] != value:
            w.fail("exchange %d: transact returned %s = %r instead of %r" % (k, key, got[key], value))


def check(w, txns, replies):
    recs, begun = w.log["recs"], w.log["begun"]
    for n in ("RDY", "TICK", "BACK", "SAY"):
        if w.trace[n][0][1]:
            w.fail("before exchange 0: %s was not at its idle level 0 after setup" % n)
    first = recs[0]["call"] if recs else 1 << 60
    for n in ("TICK", "BACK", "SAY"):
        if w.edges(n, 0, first):
            w.fail("before exchange 0: %s moved before CALL rose" % n)
    ready = w.edges("RDY")
    over = 0
    for k in range(len(txns)):
        if k >= len(recs):
            w.fail("exchange %d did not take place: the host saw no RDY for it in time" % k)
        rec = recs[k]
        if rec["end"] is None:
            w.fail("exchange %d was not finished on the wires" % k)
        if len(ready) < 2 * k + 2:
            w.fail("exchange %d: RDY must rise before and fall during each exchange" % k)
        rise, fall = ready[2 * k][0], ready[2 * k + 1][0]
        if rise < begun[k] - GRACE:
            w.fail("exchange %d: RDY rose before transact was called for this exchange" % k)
        if rise < over - GRACE:
            w.fail("exchange %d: RDY rose before the previous exchange was over" % k)
        if fall < rec["call"]:
            w.fail("exchange %d: RDY fell before CALL rose" % k)
        if fall > rec["call"] + 300 + GRACE:
            w.fail("exchange %d: RDY fell %d ticks after CALL rose, allowed are 300" % (k, fall - rec["call"]))
        stop = recs[k + 1]["call"] if k + 1 < len(recs) else 1 << 60
        over = check_wires(w, k, rec, stop)
        if k >= len(replies):
            w.fail("exchange %d: transact returned nothing" % k)
        check_return(w, k, replies[k], rec["want"]["ret"])
    if len(ready) > 2 * len(txns):
        w.fail("after the last exchange: RDY rose again")
