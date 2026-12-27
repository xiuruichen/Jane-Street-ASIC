"""Test of a Trefoil caddy: plays the controller."""
WIRES = {"ASK": "in", "TELL": "out", "RDY": "out"}
IDLE = {"ASK": 0}
READY = "RDY"
MAX_TICKS = 1_200_000
TAIL = 3000

GRACE = 2
S, M, L, K = 0, 1, 2, 3
SPANS = {S: (40, 48, 56), M: (72, 80, 88), L: (104, 112, 120), K: (164, 176, 188)}
COUNT, DRAW, SURVEY, NOTICE = 3, 5, 9, 14
SIZES = {COUNT: 10, DRAW: 22, SURVEY: 8, NOTICE: 24}
NAMES = {COUNT: "COUNT", DRAW: "DRAW", SURVEY: "SURVEY", NOTICE: "NOTICE"}
REPLY_MIN, REPLY_MAX, RDY_MAX = 30, 150, 400
CASES = ("count", "draw", "draw all", "survey", "notice", "comb A", "comb B", "repeat",
         "first is M", "unknown kind", "wrong length", "short stock")


def transactions(rng):
    return [{"lot": rng.randint(0, 65535), "stock": [rng.randint(0, 4094) for _ in range(4)]} for _ in CASES]


# ---- coding ----
def to_bits(value, width):
    return [value >> i & 1 for i in range(width)]


def to_int(bits):
    return sum(b << i for i, b in enumerate(bits))


def check_bits(data):
    a = [sum(data[j::3]) % 2 for j in range(3)]
    b = [1 - sum(v for i, v in enumerate(data) if i // 3 % 4 == j) % 2 for j in range(4)]
    return a + b


def to_steps(bits):
    out, last = [], M
    for b in bits:
        last = (last + (2 if b else 1)) % 3
        out.append(last)
    return out


# ---- what the controller sends ----
def plain(rng, kind, slot=None, amount=None):
    data = to_bits(kind, 4) + to_bits(rng.randint(0, 15), 4)
    if kind in (COUNT, DRAW):
        data += to_bits(rng.randint(0, 3) if slot is None else slot, 2)
    if kind == DRAW:
        data += to_bits(rng.randint(0, 4095) if amount is None else amount, 12)
    if kind == NOTICE:
        data += to_bits(rng.randint(0, 65535), 16)
    return data


def request(rng, case, txn):
    """Returns the data bits, the bit intervals, whether the request is damaged, and a name for complaints."""
    slot = rng.randint(0, 3)
    stock = txn["stock"][slot]
    if case == "repeat":
        # One data bit and the two check bits that cover it are sent as equal lengths. Read all as 1 or all as 0,
        # the check bits fit, so only the rule about equal lengths shows the damage.
        while True:
            data = plain(rng, rng.choice(sorted(SIZES)))
            i = rng.randrange(len(data))
            bits = data + check_bits(data)
            equal = (i, len(data) + i % 3, len(data) + 3 + i // 3 % 4)
            if all(bits[q] for q in equal):
                break
        steps, last = [], M
        for q, b in enumerate(bits):
            if q not in equal:
                last = (last + (2 if b else 1)) % 3
            steps.append(last)
        return data, steps, True, "damaged request, equal lengths in a row"
    if case == "first is M":
        # Only the first interval is wrong. Bit 0 is 0 in a NOTICE and 1 in the others, so the check bits fit
        # for a device that reads this M as 0 or as 1, each in half of the runs.
        data = plain(rng, rng.choice((NOTICE, rng.choice((COUNT, DRAW, SURVEY)))))
        steps = [M] + to_steps((data + check_bits(data))[1:])
        return data, steps, True, "damaged request, first bit interval is M"
    if case in ("comb A", "comb B"):
        data = plain(rng, rng.choice(sorted(SIZES)))
        check = check_bits(data)
        if case == "comb A":           # two bits of one B group
            i = rng.choice([i for i in range(len(data) - 1) if i % 3 < 2])
            other = i + 1
        else:                           # two bits of one A group
            i = rng.randrange(len(data) - 3)
            other = i + 3
        data[i] ^= 1
        data[other] ^= 1
        return data, to_steps(data + check), True, "damaged request, wrong check bits"
    if case == "unknown kind":
        kind = rng.choice([x for x in range(16) if x not in SIZES])
        size = rng.randrange(8, 29, 2)
        data = to_bits(kind, 4) + [rng.randint(0, 1) for _ in range(size - 4)]
        name = "request of unknown kind %d" % kind
    elif case == "wrong length":
        kind = rng.choice(sorted(SIZES))
        size = rng.choice([n for n in range(8, 29, 2) if n != SIZES[kind]])
        data = to_bits(kind, 4) + [rng.randint(0, 1) for _ in range(size - 4)]
        name = "%s request with %d data bits" % (NAMES[kind], size)
    elif case == "short stock":
        amount = rng.choice((stock + 1, rng.randint(stock + 1, 4095)))
        data = plain(rng, DRAW, slot, amount)
        name = "DRAW request above the stock"
    elif case == "draw all":
        data = plain(rng, DRAW, slot, stock)
        name = "DRAW request for the whole stock"
    elif case == "draw":
        data = plain(rng, DRAW, slot, rng.randint(0, stock))
        name = "DRAW request"
    else:
        kind = {"count": COUNT, "survey": SURVEY, "notice": NOTICE}[case]
        data = plain(rng, kind)
        name = NAMES[kind] + " request"
    return data, to_steps(data + check_bits(data)), False, name


# ---- what the sheet demands ----
def demanded(data, damaged, txn):
    """Returns the fields of the reply (None: no reply) and the return value of transact."""
    def refuse(tag, reason, detail):
        return ([("status", 6, 4), ("tag", tag, 4), ("reason", reason, 4), ("detail", detail, 12)],
                {"event": "refused", "tag": tag, "reason": reason, "detail": detail})

    if damaged:
        return refuse(0, 1, 0)
    kind, tag = to_int(data[:4]), to_int(data[4:8])
    if kind not in SIZES:
        return refuse(tag, 2, kind)
    if len(data) != SIZES[kind]:
        return refuse(tag, 3, len(data))
    if kind == NOTICE:
        return None, {"event": "notice", "tag": tag, "note": to_int(data[8:24])}
    head = [("status", 10, 4), ("tag", tag, 4)]
    if kind == SURVEY:
        stocks = [("stock of slot %d" % i, v, 12) for i, v in enumerate(txn["stock"])]
        return head + [("lot", txn["lot"], 16)] + stocks, {"event": "survey", "tag": tag}
    slot = to_int(data[8:10])
    stock = txn["stock"][slot]
    if kind == COUNT:
        return head + [("left", stock, 12)], {"event": "count", "tag": tag, "slot": slot, "left": stock}
    amount = to_int(data[10:22])
    if amount > stock:
        return refuse(tag, 4, stock)
    return (head + [("left", stock - amount, 12)],
            {"event": "draw", "tag": tag, "slot": slot, "amount": amount, "left": stock - amount})


# ---- the controller ----
def peers(w, txns):
    w.log.update(begin=[], first=[], over=[], returned=[], want=[], names=[], quiet=-1, finished=0)
    return [clerk(w, len(txns)), doorman(w, len(txns)), controller(w, txns)]


def doorman(w, n):
    """Notes when each transact returned, up to 4 ticks late, never early."""
    for k in range(n):
        while w.done < k:
            yield from w.sleep(4)
        w.log["returned"].append(w.t)


def clerk(w, n):
    """Notes when each exchange was asked for."""
    for k in range(n):
        while w.txn < k:
            yield from w.change("*")
        w.log["begin"].append(w.t)


def controller(w, txns):
    cases = list(CASES)
    w.rng.shuffle(cases)
    for k, txn in enumerate(txns):
        data, steps, damaged, name = request(w.rng, cases[k], txn)
        fields, value = demanded(data, damaged, txn)
        who = "exchange %d (%s)" % (k, name)
        yield from w.begun(k)
        yield from w.sleep(w.span(100, 400, 1500))
        w.log["first"].append(w.t + 1)
        w.log["want"].append(value)
        w.log["names"].append(who)
        level = 1
        for step in [K] + steps + [K]:
            w.drive("ASK", level)
            yield from w.sleep(w.span(*SPANS[step]))
            level ^= 1
        w.drive("ASK", 0)
        end = w.t + 1
        yield from w.until(end)
        if w.edges("TELL", w.log["quiet"] + 1, end + 1):
            w.fail("%s: TELL moved before the request was over" % who)
        if fields is None:
            if (yield from w.edge("TELL", "any", 600)) is not None:
                w.fail("%s: a NOTICE must not be answered, but TELL moved" % who)
            w.log["quiet"] = w.t
            w.log["over"].append(end)
        else:
            yield from listen(w, who, end, fields)
            w.log["over"].append(w.log["quiet"])
        w.log["finished"] = k + 1


def listen(w, who, end, fields):
    t = yield from w.edge("TELL", "any", 1000)
    if t is None:
        w.fail("%s: no reply came, the reply deadline is %d ticks after the request" % (who, REPLY_MAX))
    if t - end > REPLY_MAX + GRACE:
        w.fail("%s: the reply began %d ticks after the request, the reply deadline is %d" % (who, t - end, REPLY_MAX))
    if t - end < REPLY_MIN - GRACE:
        w.fail("%s: the reply began %d ticks after the request, the earliest is %d" % (who, t - end, REPLY_MIN))
    steps = []
    while True:
        now = yield from w.edge("TELL", "any", 400)
        if now is None:
            w.fail("%s: the reply stopped without a closing mark" % who)
        length, t = now - t, now
        step = next((s for s, (lo, _, hi) in SPANS.items() if lo - GRACE <= length <= hi + GRACE), None)
        if step is None:
            w.fail("%s: interval %d of the reply lasts %d ticks, which is none of S, M, L and K"
                   % (who, len(steps), length))
        if not steps and step != K:
            w.fail("%s: the reply does not start with an opening mark" % who)
        steps.append(step)
        if len(steps) > 1 and step == K:
            break
        if len(steps) > 120:
            w.fail("%s: the reply is too long and has no closing mark" % who)
    w.log["quiet"] = t
    if w.level("TELL"):
        w.fail("%s: the closing mark of the reply is low instead of high" % who)
    bits, last = [], M
    for i, step in enumerate(steps[1:-1]):
        if step == last:
            w.fail("%s: bit interval %d of the reply is as long as the one before it" % (who, i))
        bits.append(1 if (step - last) % 3 == 2 else 0)
        last = step
    size = sum(f[2] for f in fields)
    if len(bits) != size + 7:
        w.fail("%s: the reply has %d data and check bits instead of %d" % (who, len(bits), size + 7))
    data, check = bits[:-7], bits[-7:]
    if check != check_bits(data):
        w.fail("%s: the check bits of the reply are wrong for its data" % who)
    at = 0
    for name, value, width in fields:
        got = to_int(data[at:at + width])
        at += width
        if got != value:
            w.fail("%s: reply field %s is %d instead of %d" % (who, name, got, value))


def check(w, txns, replies):
    n, log = len(txns), w.log
    for name in ("TELL", "RDY"):
        if w.trace[name][0][1]:
            w.fail("%s is not low after the setup" % name)
    if log["finished"] < n:
        k = log["finished"]
        if len(log["first"]) > k:
            w.fail("%s: transact returned before the exchange was over" % log["names"][k])
        w.fail("exchange %d never took place: transact returned without a request" % k)
    for k in range(n):
        if log["returned"][k] < log["over"][k] or (k + 1 < n and log["begin"][k + 1] < log["over"][k]):
            w.fail("%s: transact returned before the exchange was over" % log["names"][k])
    if w.edges("TELL", log["quiet"] + 1):
        w.fail("TELL moved after the last exchange was over")
    ready = w.edges("RDY")
    for k in range(n):
        who, first = log["names"][k], log["first"][k]
        if len(ready) < 2 * k + 1:
            w.fail("%s: RDY did not rise for this exchange" % who)
        if k and ready[2 * k][0] <= log["over"][k - 1]:
            w.fail("%s: RDY rose before the exchange before it was over" % who)
        if ready[2 * k][0] < log["begin"][k] - GRACE:
            w.fail("%s: RDY rose before transact was called for this exchange" % who)
        if len(ready) < 2 * k + 2:
            w.fail("%s: RDY did not fall after the request began" % who)
        fall = ready[2 * k + 1][0] - first
        if fall < 0:
            w.fail("%s: RDY fell before the request began" % who)
        if fall > RDY_MAX + GRACE:
            w.fail("%s: RDY fell %d ticks after the request began, the limit is %d" % (who, fall, RDY_MAX))
    if len(ready) > 2 * n:
        w.fail("RDY rose again after the last exchange")
    for k in range(n):
        if replies[k] != log["want"][k]:
            w.fail("%s: transact returned %r instead of %r" % (log["names"][k], replies[k], log["want"][k]))
