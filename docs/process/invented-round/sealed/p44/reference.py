"""A correct QUINTRA bay, with planted faults."""

U = ["U0", "U1", "U2", "U3", "U4"]
D = ["D0", "D1", "D2", "D3", "D4"]
CODE = [7, 11, 13, 14, 15, 19, 21, 22, 23, 25, 26, 27, 28, 29, 30, 31]
LAG = 3             # the device sees the wires this late
LAST = 11           # number of the last exchange

FAULTS = {
    "wrong_check": "check field",
    "late_reaction": "later than",
    "slow_symbols": "symbol time",
    "high_nibble_first": "low nibble first",
    "lanes_reversed": "field kind",
    "last_left_out": "never started",
    "answers_refuse": "already over",
    "answers_stray": "already over",
    "no_flinch": "did not react",
    "long_flinch": "the flinch",
    "try_not_counted": "field try",
    "grants_too_much": "field grant",
    "temp_unsigned": "returned temp",
    "bad_not_counted": "returned bad",
    "stray_refuse_accepted": "returned status",
    "hangs_after_flinch": "not finished",
    "hangs_after_second_ask": "not finished",
}


def checksum(start, body):
    p, q = start, 0x3C
    for n in body:
        x = p ^ q
        p = (((x << 3) & 255 | x >> 5) + n) & 255
        q = (5 * q + p) & 255
    return [p & 15, p >> 4, q & 15, q >> 4]


def nibbles(value, count):
    return [value >> 4 * i & 15 for i in range(count)]


def number(part):
    return sum(n << 4 * i for i, n in enumerate(part))


# The worked numbers of the sheet.
_ASK = [1, 0, 2, 1, 7, 0, 11, 4, 8, 12, 0]
_OFFER = [6, 9, 3, 7, 0, 11, 4, 0, 10, 1, 4, 6, 9, 0, 7, 1, 14, 5, 2, 13]
_TAKE = [12, 14, 5, 2, 13, 6, 9, 0]
assert checksum(0x5A, _ASK) == [7, 15, 4, 15], "sheet: check of the ASK"
assert checksum(0xA5, _OFFER) == [1, 6, 4, 12], "sheet: check of the OFFER"
assert checksum(0x5A, _TAKE) == [15, 10, 14, 12], "sheet: check of the TAKE"
_s, _levels = 0, []
for _n in _ASK + [7, 15, 4, 15]:
    _s ^= CODE[_n]
    _levels.append(_s)
assert _levels == [11, 12, 1, 10, 28, 27, 0, 15, 24, 4, 3, 21, 10, 5, 26], "sheet: levels of the ASK"


def setup(d):
    for n in U:
        d.drive(n, 0)
    d.release("TIE")


def send(d, fields):
    """fields: list of (value, count). Returns the tick at which TIE rose."""
    body = []
    for value, count in fields:
        part = nibbles(value, count)
        body += part[::-1] if d.fault == "high_nibble_first" else part
    check = checksum(0x5A, body)
    if d.fault == "wrong_check":
        check[2] ^= 1
    d.drive("TIE", 0)
    state, at = 0, d.t + d.span(60, 90, 120)
    for j, n in enumerate(body + check):
        if j:
            at += 120 if d.fault == "slow_symbols" else d.span(64, 80, 96)
        lanes = [i for i in range(5) if CODE[n] >> i & 1]
        late = [0] + [d.span(0, 2, 6) for _ in lanes[1:]]
        for wait, i in sorted(zip(late, lanes)):
            yield from d.until(at + wait)
            state ^= 1 << i
            d.drive(U[4 - i if d.fault == "lanes_reversed" else i], state >> i & 1)
    yield from d.until(at + d.span(60, 90, 120))
    d.release("TIE")
    rise = d.t + 1
    yield from d.until(rise + d.span(20, 50, 80) - 1)
    for n in U:
        d.drive(n, 0)
    return rise


def flinch(d):
    d.drive("TIE", 0)
    yield from d.sleep(300 if d.fault == "long_flinch" else d.span(160, 200, 240))
    d.release("TIE")
    rise = d.t + 1
    yield from d.sleep(20)                              # until the device sees its own release
    return rise


def receive(d, patience):
    """Returns (tick at which TIE rose, masks), or None if nothing came."""
    if (yield from d.wait("TIE", 0, patience)) is None:
        return None
    old, masks = 0, []
    while d.level("TIE") == 0:
        name = yield from d.change(D + ["TIE"], 10000)
        if name is None or name == "TIE":
            break
        yield from d.sleep(12)                          # all lanes have settled
        new = sum(d.level(n) << i for i, n in enumerate(D))
        masks.append(new ^ old)
        old = new
    return d.t - LAG, masks


def decode(masks):
    """Body of the message, or None if it is damaged."""
    if any(m not in CODE for m in masks):
        return None
    got = [CODE.index(m) for m in masks]
    if len(got) != {6: 24, 9: 13}.get(got[0]) or checksum(0xA5, got[:-4]) != got[-4:]:
        return None
    return got[:-4]


def transact(d, txn, k):
    out = dict.fromkeys(("status", "asks", "bad", "charge", "volts", "limit", "temp", "grant", "why", "reason", "wait"))
    out.update(status="silent", asks=1, bad=0)
    if d.fault == "last_left_out" and k == LAST:
        return out

    def react(rise):
        ticks = 700 if d.fault == "late_reaction" else d.span(120, 330, 540)
        yield from d.until(rise + ticks - 1)

    def ask(attempt):
        if d.fault == "try_not_counted":
            attempt = 0
        return (yield from send(d, [(1, 1), (attempt, 1), (txn["bay"], 2), (txn["ticket"], 4), (txn["want"], 3)]))

    rise = yield from ask(0)
    while True:
        hangs = (d.fault == "hangs_after_flinch" and out["bad"]) or (d.fault == "hangs_after_second_ask" and out["asks"] == 2)
        heard = yield from receive(d, None if hangs else d.span(2400, 3000, 19900))   # counted from the relax
        if heard is None:
            out["status"] = "silent"
            break
        rise, masks = heard
        if not masks:                                   # the pack flinched
            if out["asks"] == 2:
                out["status"] = "unheard"
                break
            out["asks"] = 2
            yield from react(rise)
            rise = yield from ask(1)
            continue
        body = decode(masks)
        if body is None:
            out["bad"] += 1
            if out["bad"] == 2 or d.fault == "no_flinch":
                out["status"] = "damaged"
                break
            yield from react(rise)
            rise = yield from flinch(d)
            continue
        offer = body[0] == 6
        stray = number(body[3:7] if offer else body[2:6]) != txn["ticket"]
        if stray and (offer or d.fault != "stray_refuse_accepted"):
            out["status"] = "stray"
            if d.fault == "answers_stray":
                yield from react(rise)
                rise = yield from send(d, [(10, 1), (number(body[-4:]), 4), (0, 1)])
            break
        if not offer:
            out.update(status="refused", reason=body[1], wait=number(body[6:9]))
            if d.fault == "answers_refuse":
                yield from react(rise)
                rise = yield from send(d, [(10, 1), (0, 4), (0, 1)])
            break
        volts, limit, raw, seal = number(body[7:11]), number(body[11:14]), number(body[14:16]), number(body[16:20])
        temp = raw - 256 if raw > 127 else raw
        out.update(charge=number(body[1:3]), volts=volts, limit=limit, temp=raw if d.fault == "temp_unsigned" else temp)
        why = (1 if volts > txn["vmax"] else 0) + (2 if limit < txn["need"] else 0) + (0 if 0 <= temp <= 45 else 4)
        yield from react(rise)
        if why:
            out.update(status="passed", why=why)
            rise = yield from send(d, [(10, 1), (seal, 4), (why, 1)])
        else:
            grant = txn["want"] if d.fault == "grants_too_much" else min(txn["want"], limit)
            out.update(status="granted", grant=grant)
            rise = yield from send(d, [(12, 1), (seal, 4), (grant, 3)])
        break
    yield from d.until(rise + d.span(400, 450, 600))    # the pause before the next exchange
    if d.fault == "bad_not_counted":
        out["bad"] = 0
    return out
