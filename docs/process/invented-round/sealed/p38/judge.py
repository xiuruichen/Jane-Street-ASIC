"""Test of a QUARTERDECK device: plays the load and checks the supply shelf."""

WIRES = {"RDY": "out", "HAIL": "in", "BEAT": "out", "PA": "in", "PB": "in", "DA": "out", "DB": "out"}
IDLE = {"HAIL": 0, "PA": 0, "PB": 0}
READY = "RDY"
MAX_TICKS = 1_200_000
TAIL = 3000

G = 2                                               # grace on every limit
ASK, PROBE, NOTE, YIELD = range(4)
NAMES = ("ASK", "PROBE", "NOTE", "YIELD")
RING = ((0, 0), (1, 0), (1, 1), (0, 1))             # position -> (A, B)
EXCHANGES = 12
ALWAYS = ("whole_no", "half_ok", "half_cut", "quote_ok", "probe_one", "probe_more", "note", "yield_ok", "yield_cap")
GRANTS = (("whole_ok", "part_cut"), ("part_ok", "part_cut"), ("part_ok", "quote_cut"))      # MODE 1 is in every run
REFUSALS = ("part_no", "half_no", "half_one", "quote_no")


def choose_cases(rng):
    """Twelve cases: nine fixed ones, a full and a reduced grant, and a refusal of a MODE other than 0."""
    cases = list(ALWAYS) + list(rng.choice(GRANTS)) + [rng.choice(REFUSALS)]
    rng.shuffle(cases)
    return cases


def transactions(rng):
    out = []
    for _ in range(EXCHANGES):
        floor = rng.randint(50, 600)
        head = [rng.randint(floor + 200, 3000), rng.randint(floor + 200, 3000),
                rng.randint(floor + 1, 3500), rng.randint(0, floor)]
        rng.shuffle(head)
        out.append({"headroom": head, "floor": floor, "cap": rng.randint(max(head) + 1, 4000)})
    return out


def quarters(value, n):
    return [(value >> (2 * i)) & 3 for i in range(n)]


def build(rng, case, txn):
    """The request of one exchange: a dict with kind, rail, mode and amount or data."""
    head, floor, cap = txn["headroom"], txn["floor"], txn["cap"]
    rich = rng.choice([r for r in range(4) if head[r] > floor])
    poor = rng.choice([r for r in range(4) if head[r] <= floor])
    v = head[rich] - floor
    if case in ("whole_ok", "half_ok"):
        return dict(kind=ASK, rail=rich, mode=0 if case == "whole_ok" else 2,
                    amount=rng.choice((v, rng.randint(1, v))))
    if case in ("part_ok", "quote_ok"):             # less than V, so that a grant of V is wrong
        rail = rng.choice([r for r in range(4) if head[r] >= floor + 200])
        return dict(kind=ASK, rail=rail, mode=1 if case == "part_ok" else 3,
                    amount=rng.randint(1, head[rail] - floor - 1))
    if case == "whole_no":
        return dict(kind=ASK, rail=rich, mode=0, amount=rng.choice((v + 1, rng.randint(v + 1, 4095))))
    if case == "part_cut":
        return dict(kind=ASK, rail=rich, mode=1, amount=rng.randint(v + 1, 4095))
    if case in ("part_no", "quote_no"):
        return dict(kind=ASK, rail=poor, mode=1 if case == "part_no" else 3, amount=rng.randint(1, 4095))
    if case == "half_one":                          # half of 1 is 0: nothing to grant
        return dict(kind=ASK, rail=poor, mode=2, amount=1)
    if case == "half_cut":
        return dict(kind=ASK, rail=rich, mode=2, amount=rng.randint(v + 1, min(2 * v + 1, 4095)))
    if case == "half_no":
        rail = rng.choice([r for r in range(4) if head[r] - floor <= 2000])
        return dict(kind=ASK, rail=rail, mode=2, amount=rng.randint(2 * max(0, head[rail] - floor) + 2, 4095))
    if case == "quote_cut":
        return dict(kind=ASK, rail=rich, mode=3, amount=rng.randint(v + 1, 4095))
    if case == "probe_one":
        return dict(kind=PROBE, rail=rng.randint(0, 3), mode=0)
    if case == "probe_more":                        # always passes from rail 3 to rail 0
        mode = rng.randint(1, 3)
        return dict(kind=PROBE, rail=rng.randint(4 - mode, 3), mode=mode)
    if case == "note":
        mode = rng.choice((0, 1, 2, 3, 3, 3))
        data = [rng.randint(0, 255) for _ in range(2 * mode + 2)]
        if data == data[::-1]:                      # the byte order must show
            data[0] ^= 1
        return dict(kind=NOTE, rail=rng.randint(0, 3), mode=mode, data=data)
    rail = rng.randint(0, 3)
    room = cap - head[rail]
    amount = rng.randint(1, room) if case == "yield_ok" else rng.randint(room + 1, 4095)
    return dict(kind=YIELD, rail=rail, mode=rng.randint(0, 3), amount=amount)


def encode(msg):
    out = [msg["kind"], msg["rail"], msg["mode"]]
    if "amount" in msg:
        out += quarters(msg["amount"], 6)
    for b in msg.get("data", ()):
        out += quarters(b, 4)
    return out


def expect(txn, msg):
    """(reply fields as (name, value, quarters), return value of transact)"""
    kind, rail, mode = msg["kind"], msg["rail"], msg["mode"]
    head = txn["headroom"]
    h = head[rail]
    ret = {"kind": NAMES[kind], "rail": rail}
    if kind == NOTE:
        return [], dict(ret, data=list(msg["data"]))
    if kind == PROBE:
        fields = [("LEAD", 3, 1)]
        for i in range(mode + 1):
            r = (rail + i) % 4
            fields.append(("headroom of rail %d" % r, head[r], 6))
        return fields, dict(ret, count=mode + 1)
    amount = msg["amount"]
    if kind == YIELD:
        lead, left = (2, h + amount) if h + amount <= txn["cap"] else (1, txn["cap"])
        return [("LEAD", lead, 1), ("LEFT", left, 6)], dict(ret, mode=mode, amount=amount, lead=lead, left=left)
    v = max(0, h - txn["floor"])
    if amount <= v:
        lead, grant = 2, amount
    elif mode in (1, 3) and v > 0:
        lead, grant = 1, v
    elif mode == 2 and 0 < amount // 2 <= v:
        lead, grant = 1, amount // 2
    else:
        lead, grant = 0, 0
    left = h if mode == 3 else h - grant
    return ([("LEAD", lead, 1), ("GRANT", grant, 6), ("LEFT", left, 6)],
            dict(ret, mode=mode, amount=amount, lead=lead, grant=grant, left=left))


# ---- the load ----
def rise(w, who, what, t0, lo, hi):
    """The next rise of BEAT, which must come lo..hi ticks after t0."""
    t = yield from w.edge("BEAT", "rise", t0 + hi + G + 1 - w.t)
    if t is None or t - t0 > hi + G:
        w.fail("%s: %s: BEAT did not rise within the allowed %d ticks" % (who, what, hi))
    if t - t0 < lo - G:
        w.fail("%s: %s: BEAT rose after %d ticks, too early, the minimum is %d" % (who, what, t - t0, lo))
    return t


def fall(w, who, what, t0):
    """The fall of BEAT that ends the pulse begun at t0."""
    t = w.t
    if w.level("BEAT"):
        t = yield from w.edge("BEAT", "fall", t0 + 72 + G + 1 - w.t)
    if t is None or t - t0 > 72 + G:
        w.fail("%s: %s: BEAT was high for more than 72 ticks" % (who, what))
    if t - t0 < 48 - G:
        w.fail("%s: %s: BEAT was high for %d ticks, the minimum is 48" % (who, what, t - t0))
    return t


def not_returned(w, k, who):
    if w.done >= k:
        w.fail("%s: transact returned before the exchange was over" % who)


def return_watch(w, k, rec):
    """From the last rise of BEAT until the reply must be over: note the tick at which transact returned."""
    end = w.t + 72 + 200 + 4 * G
    while w.t < end:
        if w.done >= k:
            rec["back"] = w.t
            return
        yield from w.sleep(1)


def load(w, txns, msgs):
    for k in range(len(txns)):
        msg = msgs[k]
        who = "exchange %d (%s)" % (k, NAMES[msg["kind"]])
        n_reply = sum(f[2] for f in expect(txns[k], msg)[0])
        yield from w.begun(k)
        yield from w.sleep(w.span(100, 400, 2000) - 1)
        w.drive("HAIL", 1)
        rec = {"hail": w.t + 1, "req": [], "end": None, "rep": [], "back": None, "complete": False}
        w.log["ex"].append(rec)

        pos, last, lo, hi = 0, w.t + 1, 120, 600
        what = "first pulse after HAIL rose"
        for i, q in enumerate(encode(msg)):
            r = yield from rise(w, who, what, last, lo, hi)
            what = "request, pulse %d" % (i + 1)
            pos = (pos + q) % 4
            early = yield from w.change("BEAT", w.span(4, 15, 30) - 1)
            if early is None:
                w.drive("PA", RING[pos][0])
                w.drive("PB", RING[pos][1])
            last = yield from fall(w, who, what, r)
            rec["req"].append((r, last))
            what, lo, hi = "request, low time after pulse %d" % (i + 1), 48, 120

        extra = yield from w.change("BEAT", w.span(60, 100, 200) - 1)
        if extra is not None:
            w.fail("%s: BEAT gave more pulses than the request has quarters (%d)" % (who, len(rec["req"])))
        not_returned(w, k, who)
        for name in ("HAIL", "PA", "PB"):
            w.drive(name, 0)
        rec["end"] = last = w.t + 1

        what, lo, hi = "reply deadline after HAIL fell", 60, 480
        for i in range(n_reply):
            r = yield from rise(w, who, what, last, lo, hi)
            not_returned(w, k, who)
            if i == n_reply - 1:
                w.add_peer(return_watch(w, k, rec))
            last = yield from fall(w, who, "reply, pulse %d" % (i + 1), r)
            rec["rep"].append((r, last))
            what, lo, hi = "reply, low time after pulse %d of %d" % (i + 1, n_reply), 48, 120
        rec["complete"] = True


def ready_watch(w, n):
    if w.level("RDY"):
        w.fail("RDY is high before transact was called for exchange 0")
    for k in range(n):
        yield from w.edge("RDY", "rise")
        if w.txn < k:
            w.fail("exchange %d: RDY rose before transact was called for this exchange" % k)
        first = yield from w.change(("RDY", "HAIL"))
        if first == "RDY":
            w.fail("exchange %d: RDY fell before HAIL rose" % k)
        if (yield from w.wait("RDY", 0, 300 + G)) is None:
            w.fail("exchange %d: RDY did not go low within 300 ticks after HAIL rose" % k)
    yield from w.edge("RDY", "rise")
    w.fail("RDY rose again after the last exchange")


def peers(w, txns):
    msgs = [build(w.rng, c, t) for c, t in zip(choose_cases(w.rng), txns)]
    w.log["msgs"], w.log["ex"] = msgs, []
    return [ready_watch(w, len(txns)), load(w, txns, msgs)]


# ---- after the run ----
def check_data_wires(w, who, rec, stop):
    """DA and DB of an exchange with a reply: changes only where allowed."""
    rep = rec["rep"]
    slots = [(rec["end"], rep[0][0] - 12 + G)]
    slots += [(rep[i][1] + 12 - G, rep[i + 1][0] - 12 + G) for i in range(len(rep) - 1)]
    slots.append((rep[-1][1] + 12 - G, rep[-1][1] + 200 + G))
    for name in ("DA", "DB"):
        used = set()
        for t, _ in w.edges(name, rec["hail"], stop):
            if t < rec["end"]:
                w.fail("%s: %s changed before HAIL fell" % (who, name))
            if t > slots[-1][1]:
                w.fail("%s: %s changed after the end of the reply (more than 200 ticks after the last BEAT fall)"
                       % (who, name))
            slot = next((i for i, (a, b) in enumerate(slots) if a <= t <= b), None)
            if slot is None:
                w.fail("%s: %s changed when it must be steady (from 12 ticks before BEAT rises to 12 ticks after it falls)"
                       % (who, name))
            if slot in used:
                w.fail("%s: %s changed more than once between two pulses of the reply" % (who, name))
            used.add(slot)
        if w.level_at(name, slots[-1][1]):
            w.fail("%s: %s was not back at 0 within 200 ticks after the last BEAT fall of the reply" % (who, name))


def check(w, txns, replies):
    ex, msgs, n = w.log["ex"], w.log["msgs"], len(txns)
    first = ex[0]["hail"] if ex else 1 << 60
    for name in ("BEAT", "DA", "DB"):
        if w.trace[name][0][1] or w.edges(name, 0, first):
            w.fail("%s was not at its idle level 0 before the first exchange" % name)

    for k, rec in enumerate(ex):
        msg = msgs[k]
        who = "exchange %d (%s)" % (k, NAMES[msg["kind"]])
        if not rec["complete"]:
            w.fail("%s: the run ended before the exchange was complete" % who)
        stop = ex[k + 1]["hail"] if k + 1 < len(ex) else 1 << 60
        fields, result = expect(txns[k], msg)

        if not fields:
            for name in ("BEAT", "DA", "DB"):
                if w.edges(name, rec["end"], stop):
                    w.fail("%s: %s moved after the request, but a NOTE must not be answered" % (who, name))
                if name != "BEAT" and w.edges(name, rec["hail"], rec["end"]):
                    w.fail("%s: %s changed before HAIL fell" % (who, name))
        else:
            if w.edges("BEAT", rec["rep"][-1][1] + 1, stop):
                w.fail("%s: BEAT gave more pulses than the reply has quarters (%d)" % (who, len(rec["rep"])))
            check_data_wires(w, who, rec, stop)
            over = max([rec["rep"][-1][1]] + [t for name in ("DA", "DB") for t, _ in w.edges(name, rec["end"], stop)])
            if rec["back"] is not None and rec["back"] < over - G:
                w.fail("%s: transact returned before the exchange was over (DA and DB not yet back at 0)" % who)
            pos, got = 0, []
            for r, _ in rec["rep"]:
                new = RING.index((w.level_at("DA", r), w.level_at("DB", r)))
                got.append((new - pos) % 4)
                pos = new
            i = 0
            for name, value, size in fields:
                seen = sum(q << (2 * j) for j, q in enumerate(got[i:i + size]))
                i += size
                if seen != value:
                    w.fail("%s: reply field %s was %d, it should be %d" % (who, name, seen, value))

        if k >= len(replies) or replies[k] != result:
            w.fail("%s: transact returned %r, it should be %r"
                   % (who, replies[k] if k < len(replies) else None, result))

    if len(ex) < n:
        w.fail("exchange %d never took place: RDY did not rise for it" % len(ex))
