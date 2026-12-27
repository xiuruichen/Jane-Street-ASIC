"""Test for CASKET. Plays the cartridge and judges the dispensing head."""

WIRES = {"LINE": "od"}
IDLE = {}
READY = None
MAX_TICKS = 1_200_000
TAIL = 3000

CELL, TOL, GRACE = 60, 6, 2
OVER = 360                      # high for this long: the message is over
REPLY_MIN, REPLY_MAX = 400, 600
SILENCE, PAUSE = 2000, 600
PATIENCE = 100_000              # 9 exchanges with this wait and all messages stay below MAX_TICKS

TYPES = {"ASK": 0x9, "OFFER": 0x6, "REFUSE": 0xA, "TAKE": 0x3, "PASS": 0xC, "AGAIN": 0x5}
NAMES = {v: n for n, v in TYPES.items()}
LAYOUT = {                      # fields after the type: (name, nibbles)
    "ASK": (("tag", 1), ("item", 2), ("want", 3), ("least", 3)),
    "OFFER": (("tag", 1), ("grant", 3), ("stock", 3), ("token", 4)),
    "REFUSE": (("tag", 1), ("reason", 1)),
    "TAKE": (("tag", 1), ("amount", 3), ("receipt", 4)),
    "PASS": (("tag", 1), ("short", 3)),
    "AGAIN": (("tag", 1), ("count", 1)),
}

# every run contains each of these once: name -> number of damaged answers before the final one
CASES = {"full": 0, "silent": 0, "stale_refuse": 0, "stale": 1, "fix": 1, "refuse": 1, "fix_silent": 1,
         "pass": 2, "broken": 3}


# ---- coding ----
def nibbles(value, n):
    return [(value >> (4 * i)) & 15 for i in range(n - 1, -1, -1)]


def crc(nibs):
    reg = 0x6B5
    for v in nibs:
        for i in range(4):
            x = (reg >> 11) ^ ((v >> i) & 1)
            reg = (reg << 1) & 0xFFF
            if x:
                reg ^= 0x9D3
    return reg


def seal(nibs):
    return nibs + nibbles(crc(nibs), 3)


def message(name, **fields):
    out = [TYPES[name]]
    for f, n in LAYOUT[name]:
        out += nibbles(fields[f], n)
    return seal(out)


def quads(nibs):
    out = []
    for v in nibs:
        b = [(v >> i) & 1 for i in range(4)]
        out += [b[0], b[1], 1 - b[1], b[2], b[3]]
    return out


def to_runs(cells):
    out = []
    for c in cells:
        if out and out[-1][0] == c:
            out[-1][1] += 1
        else:
            out.append([c, 1])
    return out


def frame(body, low=8, closing=(1, 0)):
    return [0] * low + [1] + body + list(closing)


def damage(rng, kind, nibs):
    """Cells of a frame that carries nibs, but damaged in one way only, as far as that is possible."""
    body = nibs[:-3]
    if kind == "start":
        return frame(quads(nibs), low=rng.choice((7, 9)))
    if kind == "closing":                       # its high cell is missing
        return frame(quads(nibs), closing=(0, 0))
    if kind in ("many", "few"):                 # one to four cells too many or too few before the closing mark
        while True:
            cells, n = quads(nibs), rng.randint(1, 4)
            cells = frame(cells + [rng.randrange(2) for _ in range(n)] if kind == "many" else cells[:-n])
            if all(m <= 5 for _, m in to_runs(cells)[1:]):
                return cells
    if kind == "flip":                          # not in the type, so that only the check field shows it
        while True:
            bad = list(nibs)
            for _ in range(rng.randint(1, 3)):
                bad[rng.randrange(1, len(bad))] ^= 1 << rng.randrange(4)
            if seal(bad[:-3]) != bad:
                return frame(quads(bad))
    if kind == "hinge":                         # the type quad always qualifies
        order = list(range(len(nibs)))
        rng.shuffle(order)
        for q in order:
            cells = quads(nibs)
            cells[5 * q + 2] ^= 1
            cells = frame(cells)
            if all(n <= 5 for _, n in to_runs(cells)[1:]):
                return cells
    if kind == "short":
        for _ in range(rng.randint(1, min(3, len(body) - 2))):
            body.pop(rng.randrange(2, len(body)))
        return frame(quads(seal(body)))
    if kind == "long":
        for _ in range(rng.randint(1, 3)):
            body.insert(rng.randint(2, len(body)), rng.randrange(16))
        return frame(quads(seal(body)))
    assert kind == "type"
    body[0] = rng.choice([v for v in range(16) if v not in (TYPES["OFFER"], TYPES["REFUSE"])])
    return frame(quads(seal(body)))


# ---- the exchanges ----
def transactions(rng):
    out = []
    for _ in CASES:
        want = rng.randint(20, 4000)
        out.append({"tag": rng.randrange(16), "item": rng.randrange(256),
                    "want": want, "least": rng.randint(2, want - 1)})
    return out


def hear(w, k, name, after):
    """Receive one message of the device. Returns (nibbles, tick of its last edge)."""
    if after is None:
        t = w.t if w.level("LINE") == 0 else (yield from w.edge("LINE", "fall", PATIENCE + GRACE))
        if t is None:
            w.fail(f"exchange {k}: no ASK within {PATIENCE} ticks after transact was called")
        if w.log["last"] is not None:
            last, pause = w.log["last"]
            if t - last < pause - GRACE:
                w.fail(f"exchange {k}: ASK began {t - last} ticks after the last edge of the exchange before, "
                       f"but the pause must be at least {pause}")
    else:
        t = yield from w.edge("LINE", "fall", SILENCE)
        if t is None:
            w.fail(f"exchange {k}: {name} was due, but nothing came after the cartridge's message")
        if t - after < REPLY_MIN - GRACE:
            w.fail(f"exchange {k}: {name} was due, but the reply began {t - after} ticks after the cartridge's "
                   f"message, earlier than the {REPLY_MIN} ticks allowed")
        if t - after > REPLY_MAX + GRACE:
            w.fail(f"exchange {k}: {name} was due, but the next message began {t - after} ticks after the "
                   f"cartridge's message, later than the deadline of {REPLY_MAX}")
    start, level, runs = t, 0, []
    while True:
        u = yield from w.edge("LINE", "any", OVER if level else 600)
        if u is None:
            if level:
                break
            w.fail(f"exchange {k}: the device held LINE low for more than 600 ticks in {name}")
        runs.append((level, u - t))
        t, level = u, 1 - level
    w.log["heard"].append((k, start, t))
    return decode(w, k, name, runs), t


def decode(w, k, name, runs):
    where = f"exchange {k}, {name}"
    cells = []
    for i, (level, ticks) in enumerate(runs):
        n = (ticks + CELL // 2) // CELL
        if n == 0 or abs(ticks - n * CELL) > TOL + GRACE:
            w.fail(f"{where}: level number {i + 1} lasted {ticks} ticks, "
                   f"which is not a whole number of cells within {TOL} ticks")
        if i == 0:
            if n != 7:
                w.fail(f"{where}: the start mark was low for {n} cells instead of 7")
        else:
            cells += [level] * n
    if len(cells) < 3 or cells[0] != 1 or cells[-2:] != [1, 0] or (len(cells) - 3) % 5:
        w.fail(f"{where}: after the start mark there must be whole quads and then the closing mark "
               f"(one cell high, one cell low)")
    body, nibs = cells[1:-2], []
    for q in range(0, len(body), 5):
        a, b, hinge, c, d = body[q:q + 5]
        if hinge == b:
            w.fail(f"{where}: the hinge of quad {q // 5 + 1} is not the inverse of the cell before it")
        nibs.append(a | b << 1 | c << 2 | d << 3)
    if len(nibs) < 4:
        w.fail(f"{where}: the message has only {len(nibs)} quads")
    if seal(nibs[:-3]) != nibs:
        got = nibs[-3] << 8 | nibs[-2] << 4 | nibs[-1]
        w.fail(f"{where}: the check field is 0x{got:03X}, but 0x{crc(nibs[:-3]):03X} belongs to the quads before it")
    return nibs


def expect(w, k, name, after, **fields):
    """The device must now send this message. Returns the tick of its last edge."""
    nibs, end = yield from hear(w, k, name, after)
    if nibs[0] != TYPES[name]:
        w.fail(f"exchange {k}: the device sent {NAMES.get(nibs[0], 'unknown type %d' % nibs[0])}, but {name} was due")
    right = message(name, **fields)
    if len(nibs) != len(right):
        w.fail(f"exchange {k}: {name} has {len(nibs)} quads instead of {len(right)}")
    at = 1
    for f, n in LAYOUT[name]:
        got = 0
        for v in nibs[at:at + n]:
            got = got << 4 | v
        at += n
        if got != fields[f]:
            w.fail(f"exchange {k}: in {name} the field {f} is {got}, but it must be {fields[f]}")
    return end


def send(w, cells, after):
    """Send a frame of the cartridge. Returns the tick of its last edge."""
    yield from w.until(after + w.span(400, 700, 1200) - 1)
    for level, n in to_runs(cells):
        if level:
            w.release("LINE")
        else:
            w.drive("LINE", 0)
        yield from w.sleep(w.span(n * CELL - TOL, n * CELL, n * CELL + TOL))
    w.release("LINE")
    return w.t + 1


def cartridge(w, txns):
    rng = w.rng
    w.log.update(heard=[], last=None, replies={})
    plan = list(CASES)
    rng.shuffle(plan)
    # every kind of damage once per run; "hinge" belongs to the case "fix"
    last_kind = rng.choice(["flip", "short", "long", "type", "few"])        # the third one of "broken"
    kinds = [x for x in ("flip", "short", "long", "type", "few", "many", "start", "closing") if x != last_kind]
    rng.shuffle(kinds)
    for k, txn in enumerate(txns):
        case = plan[k]
        tag, want, least = txn["tag"], txn["want"], txn["least"]
        # what the cartridge has to say
        grant = {"full": rng.randint(want + 1, 4095), "pass": rng.randint(0, least - 1), "fix": least,
                 }.get(case, rng.randint(least, want - 1))
        stock, token, reason = rng.randint(grant, 4095), rng.randrange(65536), rng.randrange(16)
        told = (tag + rng.randint(1, 15)) % 16 if case in ("stale", "stale_refuse") else tag
        if case in ("refuse", "stale_refuse"):
            answer = message("REFUSE", tag=told, reason=reason)
        else:
            answer = message("OFFER", tag=told, grant=grant, stock=stock, token=token)

        yield from w.begun(k)
        end = yield from expect(w, k, "ASK", None, tag=tag, item=txn["item"], want=want, least=least)
        again = 0
        reply = {"result": None, "amount": None, "stock": None, "token": None, "reason": None}
        for i in range(CASES[case]):
            kind = "hinge" if case == "fix" else last_kind if i == 2 else kinds.pop()
            end = yield from send(w, damage(rng, kind, answer), end)
            if i < 2:
                again += 1
                end = yield from expect(w, k, "AGAIN", end, tag=tag, count=again)
        pause = PAUSE
        if case == "broken":
            reply["result"] = "damaged"
        elif case in ("silent", "fix_silent"):
            reply["result"], pause = "silent", SILENCE
        else:
            end = yield from send(w, frame(quads(answer)), end)
            if told != tag:
                reply["result"] = "stale"
            elif case == "refuse":
                reply.update(result="refused", reason=reason)
            elif grant >= least:
                amount = min(want, grant)
                end = yield from expect(w, k, "TAKE", end, tag=tag, amount=amount, receipt=(token + amount) % 65536)
                reply.update(result="taken", amount=amount, stock=stock, token=token)
            else:
                end = yield from expect(w, k, "PASS", end, tag=tag, short=least - grant)
                reply.update(result="passed", amount=0, stock=stock, token=token)
        reply["again"] = again
        w.log["last"] = (end, pause)
        w.log["replies"][k] = reply


def peers(w, txns):
    return [cartridge(w, txns)]


def check(w, txns, replies):
    heard, right = w.log["heard"], w.log["replies"]
    # the device pulls LINE only inside the messages that were due
    if w.drives["LINE"][0][1] == 0:
        w.fail("before exchange 0: the device must let go of LINE by the end of its setup")
    for t, _ in w.drives["LINE"][1:]:
        if not any(a <= t <= b for _, a, b in heard):
            k = max((k for k, a, _ in heard if a <= t), default=0)
            w.fail(f"exchange {k}: the device pulled LINE at tick {t}, where it must stay silent")
    for k in range(len(txns)):
        if k not in right:
            if any(j == k for j, _, _ in heard):
                w.fail(f"exchange {k}: it was not carried out to its end")
            w.fail(f"exchange {k}: no ASK was sent")
    if len(replies) != len(txns):
        w.fail(f"exchange {len(replies)}: transact returned {len(replies)} results for {len(txns)} exchanges")
    for k, got in enumerate(replies):
        if not isinstance(got, dict):
            w.fail(f"exchange {k}: transact returned {got!r}, which is not a dict")
        if set(got) != set(right[k]):
            w.fail(f"exchange {k}: transact returned the keys {sorted(map(str, got))} instead of {sorted(right[k])}")
        for key, value in right[k].items():
            if type(got[key]) is not type(value) or got[key] != value:
                w.fail(f"exchange {k}: transact returned {key} = {got[key]!r}, but it must be {value!r}")
