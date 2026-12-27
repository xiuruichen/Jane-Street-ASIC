"""Test for PINCER: plays the pump head and judges the dosing controller."""

WIRES = {"CALL": "out", "ORD": "out", "BEAT": "in", "TELL": "in"}
IDLE = {"BEAT": 0, "TELL": 0}
READY = None
MAX_TICKS = 1_200_000
TAIL = 6000

GRACE = 2
GIVE_UP = 100_000       # 8 exchanges x 100_000, plus about 250_000 for the slowest traffic, stay below MAX_TICKS
LEVEL = 3
TAKEN, BUSY, GARBLED, NEVER = 0, 1, 2, 3
PULSE = {"SEAL": (100, 140), "AGAIN": (210, 270), "DROP": (320, 400)}
ORDER_FIELDS = (("kind", 2), ("try", 2), ("head", 4), ("amount", 14), ("rate", 10))


# ---- frames ----
def to_bits(value, width):
    return [(value >> (width - 1 - i)) & 1 for i in range(width)]


def to_int(bits):
    v = 0
    for b in bits:
        v = v * 2 + b
    return v


def check_bits(payload):
    c = [0, 0, 0, 0, 0, 1, 1, 1]
    for i, b in enumerate(payload):
        r = i // 5
        c[(i + 2 * r) % 5] ^= b
        c[5 + r % 3] ^= b
    return c


def order_payload(txn, n):
    values = dict(txn)
    values["try"] = n
    bits = []
    for name, width in ORDER_FIELDS:
        bits += to_bits(values[name], width)
    return bits


def answer_frame(verdict, n, head, value):
    p = to_bits(verdict, 2) + to_bits(n, 2) + to_bits(head, 4) + to_bits(value, 16)
    return p + check_bits(p)


# ---- what the user is told ----
def transactions(rng):
    kinds = [0, 0, 1, 1, 2, 2, LEVEL, LEVEL]
    rng.shuffle(kinds)
    out = []
    for kind in kinds:
        ask = kind == LEVEL
        out.append({
            "kind": kind,
            "head": rng.randint(0, 15),
            "amount": 0 if ask else rng.randint(1, 16383),
            "rate": 0 if ask else rng.randint(1, 1023),
            "floor": rng.randint(200, 60000),
        })
    return out


# ---- what the head will do ----
def make_scripts(rng, txns):
    """One list of steps per exchange. Every run has every kind of answer, a BUSY that is repeated and a BUSY
    in try 2. Which of silence, GARBLED and an unusable answer comes in try 2 changes from run to run.
    "stale X" and "damaged X" are answers with verdict X that are not usable."""
    def mixed(steps, *end):
        rng.shuffle(steps)
        return steps + list(end)

    common = [mixed(["damaged TAKEN", "stale TAKEN"], "busy"),       # BUSY in the last try: no further repeat
              ["damaged TAKEN", "never"],
              mixed(["damaged BUSY", "stale NEVER"], "never")]
    rng.shuffle(common)
    for_level = [["low"], common.pop()]
    for_rest = common + [mixed(["busy", "stale TAKEN"], "taken"),
                         ["damaged TAKEN", "low"],
                         mixed(["silent", "garbled", "stale NEVER"]),
                         mixed(["damaged NEVER", "stale BUSY"], "equal")]
    rng.shuffle(for_level)
    rng.shuffle(for_rest)
    return [(for_level if t["kind"] == LEVEL else for_rest).pop() for t in txns]


def closing(step, kind, n):
    if step in ("taken", "equal"):
        return "SEAL"
    if step == "low":
        return "SEAL" if kind == LEVEL else "DROP"
    if step == "never":
        return None
    return "AGAIN" if n < 2 else "DROP"


# ---- the head ----
def peers(w, txns):
    w.log["finished"] = 0
    w.log["expected"] = []
    w.log["tries"] = 0
    w.log["last_fall"] = None
    return [pump_head(w, txns)]


def quiet_until(w, k):
    """Wait until exchange k was asked for; nothing may move before."""
    while w.txn < k:
        name = yield from w.change(("*", "CALL", "ORD"))
        if name in ("CALL", "ORD"):
            if k == 0:
                w.fail("before exchange 0: %s left its idle level although no exchange was asked for" % name)
            w.fail("after exchange %d: %s moved although the exchange was over and the next one "
                   "was not asked for" % (k - 1, name))


def pump_head(w, txns):
    rng = w.rng
    scripts = make_scripts(rng, txns)
    # what is wrong with the unusable answers of each verdict, one entry per answer
    damages = {"TAKEN": ["payload", "stair", "band"],
               "BUSY": [rng.choice(["payload", "stair", "band"])],
               "NEVER": [rng.choice(["payload", "stair", "band"])]}
    stales = {"TAKEN": ["try", "head"], "NEVER": ["try", "head"], "BUSY": [rng.choice(["try", "head"])]}
    for bag in list(damages.values()) + list(stales.values()):
        rng.shuffle(bag)
    prev_fall = None
    for k, txn in enumerate(txns):
        yield from quiet_until(w, k)
        gap = None if prev_fall is None else (500, None)
        for n, step in enumerate(scripts[k]):
            who = "exchange %d, try %d" % (k, n)
            # CALL
            if n == 0:
                rise = yield from w.wait("CALL", 1, GIVE_UP + GRACE)
                if rise is None:
                    w.fail("%s: CALL did not rise within %d ticks" % (who, GIVE_UP))
            else:
                rise = yield from w.edge("CALL", "rise", gap[1] + 3000)
                if rise is None:
                    w.fail("%s: CALL did not rise again, but the order must be repeated" % who)
            if gap is not None:
                pause = rise - prev_fall
                if pause < gap[0] - GRACE:
                    w.fail("%s: the pause with CALL low was %d ticks, shorter than %d" % (who, pause, gap[0]))
                if gap[1] is not None and pause > gap[1] + GRACE:
                    w.fail("%s: the pause with CALL low was %d ticks, longer than %d" % (who, pause, gap[1]))

            # order burst
            yield from w.until(rise + w.span(300, 600, 2000) - 1)     # a driven level is visible one tick later
            order = []
            for h in range(40):
                w.drive("BEAT", 1 - h % 2)
                order.append(w.t + 1)
                if h < 39:
                    yield from w.sleep(w.span(60, 72, 90))
            last = w.t

            # answer
            floor, head = txn["floor"], txn["head"]
            good = rng.randint(floor + 1, 65535)
            value, pause = None, 600
            answer_end = None
            if step != "silent":
                if step == "busy":
                    v = rng.randint(1, 15)
                    pause += 200 * v
                    frame = answer_frame(BUSY, n, head, v)
                elif step == "garbled":
                    frame = answer_frame(GARBLED, n, head, 0)
                elif step == "never":
                    value = rng.randint(1, 4)
                    frame = answer_frame(NEVER, n, head, value)
                elif step.startswith(("stale", "damaged")):
                    # an answer that would lead to a wrong reaction if the device obeyed it
                    fault, name = step.split()
                    verdict, val = {"TAKEN": (TAKEN, good), "NEVER": (NEVER, rng.randint(1, 4)),
                                    "BUSY": (BUSY, rng.randint(8, 15))}[name]
                    if fault == "stale":
                        if stales[name].pop() == "try":
                            frame = answer_frame(verdict, (n + rng.randint(1, 3)) % 4, head, val)
                        else:
                            frame = answer_frame(verdict, n, (head + rng.randint(1, 15)) % 16, val)
                    else:
                        frame = answer_frame(verdict, n, head, val)
                        # in a BUSY only low bits of the value are hit, so that it still looks like a real pause
                        at = {"payload": (21 if name == "BUSY" else 8, 23),
                              "stair": (24, 28), "band": (29, 31)}[damages[name].pop()]
                        frame[rng.randint(*at)] ^= 1
                else:
                    if step == "low":
                        value = rng.choice([floor - 1, rng.randint(0, floor - 1)])
                    else:
                        value = floor if step == "equal" else good
                    frame = answer_frame(TAKEN, n, head, value)
                yield from w.until(last + w.span(300, 700, 1500))
                for h in range(32):
                    half, skew = w.span(60, 72, 90), w.span(2, 8, 20)
                    w.drive("BEAT", 1 - h % 2)
                    answer_end = w.t + 1
                    yield from w.sleep(skew)
                    w.drive("TELL", frame[31 - h // 2 if h % 2 else h // 2])
                    yield from w.sleep(half - skew)
                w.drive("TELL", 0)

            # closing
            close = closing(step, txn["kind"], n)
            limit, returned = w.t + 6000, None
            while w.level("CALL") == 1 and w.t < limit:
                if returned is None and w.done >= k:
                    returned = w.t
                yield from w.change("CALL", 1)
            fall = inspect(w, who, txn, n, step, prev_fall or 0, rise, order, answer_end, close)
            if returned is not None and returned < fall - GRACE:
                w.fail("%s: transact returned before the last CALL fall of the exchange" % who)
            w.log["tries"] += 1
            w.log["last_fall"] = prev_fall = fall
            gap = (pause - 100, pause + 100)

        if close == "SEAL":
            result = "sealed"
        elif close is None:
            result = "refused"
        else:
            result = "low" if step == "low" else "failed"
        w.log["expected"].append({"result": result, "tries": len(scripts[k]), "value": value})
        w.log["finished"] = k + 1


# ---- rules of one try ----
def inspect(w, who, txn, n, step, since, rise, order, answer_end, close):
    """Checks everything the device did in this try. Returns the tick at which CALL fell."""
    edges = [t for t, _ in w.edges("ORD", since)]
    falls = [t for t, v in w.edges("CALL", rise + 1) if v == 0]
    fall = falls[0] if falls else None
    last = order[-1]

    if fall is not None and fall < (answer_end or last):
        w.fail("%s: CALL fell before the try was closed" % who)
    if any(t < order[0] for t in edges):
        w.fail("%s: ORD must stay 0 until the first BEAT rise of the order" % who)

    # order bits
    frame = [0] * 40
    for h in range(40):
        a = order[h]
        b = order[h + 1] if h < 39 else a + 60 - GRACE
        inside = [t for t in edges if a <= t < b]
        name = "%s half of beat %d" % ("low" if h % 2 else "high", h // 2)
        if len(inside) > 1:
            w.fail("%s: ORD changed more than once in the %s of the order" % (who, name))
        if inside and inside[0] > a + 24 + GRACE:
            w.fail("%s: ORD changed %d ticks after the BEAT edge in the %s of the order, "
                   "at most 24 are allowed" % (who, inside[0] - a, name))
        frame[39 - h // 2 if h % 2 else h // 2] = w.level_at("ORD", b - 1)
    rest = [t for t in edges if t >= last + 60 - GRACE]
    if frame[20]:
        if not rest or rest[0] > last + 120 + GRACE:
            w.fail("%s: ORD was not back at 0 within 120 ticks after the last BEAT fall of the order" % who)
        rest = rest[1:]

    # order content
    want = order_payload(txn, n)
    at = 0
    for name, width in ORDER_FIELDS:
        got, exp = to_int(frame[at:at + width]), to_int(want[at:at + width])
        if got != exp:
            w.fail("%s: order field %s was %d instead of %d" % (who, name, got, exp))
        at += width
    if frame[32:] != check_bits(want):
        w.fail("%s: the check bits c0 to c7 of the order were %s instead of %s" % (
            who, "".join(map(str, frame[32:])), "".join(map(str, check_bits(want)))))

    # reaction
    if answer_end is None:
        ref, lo, hi, what = last, 2300, 2500, "the last BEAT fall of the order (the head was silent)"
    else:
        ref, lo, hi, what = answer_end, 100, 420, "the last BEAT fall of the answer"
    fault, _, verdict = step.partition(" ")
    why = {"busy": "a BUSY answer", "garbled": "a GARBLED answer", "never": "a NEVER answer",
           "stale": "a %s answer with a wrong try or head" % verdict,
           "damaged": "a %s answer with wrong check bits" % verdict,
           "silent": "silence of the head", "taken": "a TAKEN answer with left above floor",
           "equal": "a TAKEN answer with left equal to floor",
           "low": "a TAKEN answer with left below floor"}[fault]
    if step == "low" and txn["kind"] == LEVEL:
        why = "a TAKEN answer to a LEVEL order"

    if close is None:
        if rest:
            w.fail("%s: ORD moved after a NEVER answer, which must get no closing pulse" % who)
        start, thing = fall, "CALL fell"
    else:
        start, thing = (rest[0] if rest else None), "the closing pulse began"
    if start is None:
        w.fail("%s: no reaction to %s: %s" % (
            who, why, "CALL did not fall" if close is None else "there was no closing pulse on ORD"))
    if start < ref + lo - GRACE:
        w.fail("%s: %s too early, %d ticks after %s, at least %d are required" % (who, thing, start - ref, what, lo))
    if start > ref + hi + GRACE:
        w.fail("%s: %s too late, %d ticks after %s, at most %d are allowed" % (who, thing, start - ref, what, hi))
    if close is not None:
        if len(rest) < 2:
            w.fail("%s: the closing pulse on ORD did not end before CALL fell" % who)
        lo, hi = PULSE[close]
        width = rest[1] - rest[0]
        if not lo - GRACE <= width <= hi + GRACE:
            w.fail("%s: the closing pulse lasted %d ticks, but %s in try %d asks for %s with %d to %d ticks" % (
                who, width, why, n, close, lo, hi))
        if len(rest) > 2:
            w.fail("%s: ORD moved again after the closing pulse" % who)
        if fall is None:
            w.fail("%s: CALL did not fall after the closing pulse" % who)
        if not 40 - GRACE <= fall - rest[1] <= 80 + GRACE:
            w.fail("%s: CALL fell %d ticks after the closing pulse, allowed are 40 to 80" % (who, fall - rest[1]))
    return fall


# ---- after the run ----
def check(w, txns, replies):
    for name in ("CALL", "ORD"):
        if w.trace[name][0][1] != 0:
            w.fail("%s was not at its idle level 0 after the setup" % name)
    done = w.log["finished"]
    if done < len(txns):
        w.fail("exchange %d never took place completely on the wires" % done)
    if len(w.edges("CALL")) != 2 * w.log["tries"]:
        w.fail("CALL moved again after the last exchange was over")
    if w.edges("ORD", w.log["last_fall"]):
        w.fail("ORD moved again after the last exchange was over")
    if len(replies) != len(txns):
        w.fail("there were %d return values for %d exchanges" % (len(replies), len(txns)))
    for k, (got, exp) in enumerate(zip(replies, w.log["expected"])):
        if not isinstance(got, dict) or set(got) != set(exp):
            w.fail("exchange %d: the return value must be a dict with the keys result, tries and value" % k)
        for key in ("result", "tries", "value"):
            if type(got[key]) is not type(exp[key]) or got[key] != exp[key]:
                w.fail("exchange %d: the return value has %s = %r instead of %r" % (k, key, got[key], exp[key]))
