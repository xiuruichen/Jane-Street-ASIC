"""A correct HOPLINK controller, with planted faults."""

FAULTS = {
    "wrong_check": "check byte",
    "late_reaction": "between 20 and 120",
    "slow_symbols": "symbol interval",
    "pair_order": "kind byte",
    "byte_order": "dose",
    "last_left_out": "never completed",
    "answers_refusal": "must not send",
    "third_attempt": "must not send",
    "late_repetition": "between 800 and 1000",
    "no_repetition": "between 800 and 1000",
    "ignores_check": "kind byte",
    "unsigned_temp": "temp",
    "no_limit_after_repetition": "DROP was due",
    "always_drops_after_again": "GO was due",
    "second_refusal_garbled": "status",
    "second_refusal_tries": "tries",
}

D = ("D0", "D1", "D2")
H = ("H0", "H1", "H2")
LAG = 3                 # the device sees an edge this much later
LAST = 11               # number of the last exchange of a run, for the fault "last_left_out"


def setup(d):
    for n in D:
        d.drive(n, 0)


def check_byte(body, seed):
    total = seed
    for i, b in enumerate(body):
        total += (2 * i + 3) * b
    return 250 - total % 251


def seal(d, body, seed):
    c = check_byte(body, seed)
    if d.fault == "wrong_check":
        c = (c + 1) % 251
    return list(body) + [c]


def send(d, data, tick):
    """Sends a frame, first drive at the given tick. Returns the tick of its last edge on the wire."""
    shifts = (6, 4, 2, 0) if d.fault == "pair_order" else (0, 2, 4, 6)
    states = [5]
    for b in data:
        for s in shifts:
            states.append((states[-1] + 1 + (b >> s & 3)) % 8)
    states.append(1 if states[-1] == 2 else (states[-1] + 6) % 8)
    states.append(0)
    old = 0
    for new in states:
        wires = [i for i in range(3) if (old ^ new) >> i & 1]
        for late, i in sorted((d.span(0, 0, 8) if j else 0, i) for j, i in enumerate(wires)):
            yield from d.until(tick + late)
            d.drive(D[i], new >> i & 1)
        old = new
        tick += d.span(56, 64, 72) + (30 if d.fault == "slow_symbols" else 0)
    return d.t + 1


def seen(d):
    return 4 * d.level("H2") + 2 * d.level("H1") + d.level("H0")


def receive(d, limit):
    """Returns None if no frame begins before tick limit, else (bytes or None if malformed, tick of the last edge)."""
    if (yield from d.change(H, limit - d.t)) is None:
        return None
    old, pairs, good, first = 0, [], True, True
    while True:
        yield from d.until(d.t + 12)                    # the skew is over
        new = seen(d)
        step = (new - old) % 8
        if first:
            good, first = step == 5, False
        elif 1 <= step <= 4:
            pairs.append(step - 1)
        elif step == (7 if old == 2 else 6):
            break
        else:
            good = False
        old = new
        if (yield from d.change(H, 300)) is None:
            return None, d.t
    yield from d.change(H, 300)
    while seen(d) != 0:
        if (yield from d.change(H, 300)) is None:
            break
    end = d.t - LAG
    if not good or len(pairs) % 4:
        return None, end
    return [sum(p << 2 * j for j, p in enumerate(pairs[i:i + 4])) for i in range(0, len(pairs), 4)], end


def sound(data, seed, lengths, trust=False):
    if not data or lengths.get(data[0]) != len(data):
        return False
    return trust or check_byte(data[:-1], seed) == data[-1]


def transact(d, txn, k):
    res = dict.fromkeys(("status", "tries", "ticket", "load", "reason", "delivered", "temp"))
    res["tries"] = 1
    if d.fault == "last_left_out" and k == LAST:
        res["status"] = "silent"
        return res

    def react(end):
        """Tick of the first drive of a reaction to a frame that ended at tick end."""
        return end + d.span(20, 70, 120) - 1 + (150 if d.fault == "late_reaction" else 0)

    dose = [txn["dose"] >> 8, txn["dose"] & 255]
    if d.fault == "byte_order":
        dose.reverse()
    order = seal(d, [0x1D, 16 * txn["grade"] + txn["chamber"]] + dose, 90)
    end = yield from send(d, order, d.t + 1)
    seed = order[-1]
    second = None                                       # kind of the second attempt
    while True:
        window = d.span(800, 900, 1000) + (300 if d.fault == "late_repetition" else 0)
        got = yield from receive(d, end + window - 10)
        final = res["tries"] == 2 and d.fault != "third_attempt"
        if got is None:
            if final or d.fault == "no_repetition":
                res["status"] = "silent"
                return res
            res["tries"], second = 2, "ORDER"
            end = yield from send(d, order, end + window - 1)
            seed = order[-1]
            continue
        data, over = got
        trust = d.fault == "ignores_check" and res["tries"] == 1 and bool(data) and data[0] == 0x93
        if sound(data, seed, {0x93: 5, 0xA5: 3}, trust):
            break
        if final:
            res["status"] = "garbled"
            return res
        res["tries"], second = 2, "AGAIN"
        again = seal(d, [0x2E], order[-1])
        end = yield from send(d, again, react(over))
        seed = again[-1]

    if data[0] == 0xA5:
        if second and d.fault == "second_refusal_garbled":
            res["status"] = "garbled"
            return res
        if d.fault == "second_refusal_tries":
            res["tries"] = 1
        res["status"], res["reason"] = "refused", data[1]
        if d.fault == "answers_refusal":
            yield from send(d, seal(d, [0x78, 0, 0, 0], data[-1]), react(over))
        return res

    ticket, load = data[1], 256 * data[2] + data[3]
    res["ticket"], res["load"] = ticket, load
    drop = load > txn["limit"]
    if d.fault == "no_limit_after_repetition" and second == "ORDER":
        drop = False
    if d.fault == "always_drops_after_again" and second == "AGAIN":
        drop = True
    if drop:
        excess = load - txn["limit"] & 0xFFFF
        yield from send(d, seal(d, [0x78, ticket, excess >> 8, excess & 255], data[-1]), react(over))
        res["status"] = "dropped"
        return res

    go = seal(d, [0x47, ticket, (txn["limit"] - load) // 256 & 255], data[-1])
    end = yield from send(d, go, react(over))
    got = yield from receive(d, end + d.span(800, 900, 1000))
    res["status"] = "unsure"
    if got is not None:
        data = got[0]
        if sound(data, go[-1], {0xC6: 6}) and data[1] == ticket:
            temp = data[4]
            if temp > 127 and d.fault != "unsigned_temp":
                temp -= 256
            res["status"], res["delivered"], res["temp"] = "done", 256 * data[2] + data[3], temp
    return res
