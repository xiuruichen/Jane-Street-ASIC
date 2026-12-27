"""Test for CISTERN: plays the controller on the other side of the wires. The rules are in sheet.md."""
from wires import Fail

WIRES = {"LINE": "od", "RDY": "out"}
IDLE = {}
READY = "RDY"
MAX_TICKS = 900_000
TAIL = 3000

GRACE = 2
SLOT = 60
LOOK, DRAW, FILL, NOTE = 1, 6, 9, 12
DONE, PART, DENY, HUH = 3, 5, 10, 12

CASES = ("look", "draw_done", "draw_part", "draw_deny", "fill_done", "fill_part",
         "note_own", "note_all", "other", "damaged", "cut", "unknown")
SILENT = ("note_all", "other", "damaged", "cut")


def without_nod(rng):
    """The answered cases that get no nod in this run: always one DRAW and one FILL that move something (the other
    DRAW and the other FILL are nodded), and each of the remaining answered cases by chance."""
    out = {rng.choice(("draw_done", "draw_part")), rng.choice(("fill_done", "fill_part"))}
    out.update(c for c in ("look", "draw_deny", "note_own", "unknown") if rng.random() < 0.5)
    return out


def transactions(rng):
    out = []
    for _ in CASES:
        stock = rng.randint(1000, 40000)
        out.append({"id": rng.randint(0, 14), "stock": stock, "reserve": rng.randint(0, stock - 100),
                    "cap": rng.randint(stock + 100, 65535), "lot": rng.randint(0, 65535)})
    return out


# ---- numbers ----
def nibs(value, count):
    return [(value >> (4 * i)) & 15 for i in range(count)]


def check_of(seed, nibbles):
    return 240 - (seed + sum((5 * i - 2) * n for i, n in enumerate(nibbles, 1))) % 241


def build(rng, case, txn, sealed):
    """The controller's message for a case, with the reply (if any) and the return value that must follow."""
    me, stock = txn["id"], txn["stock"]
    free, room = stock - txn["reserve"], txn["cap"] - stock
    to, turn, kind, data = me, rng.randint(0, 15), DRAW, []
    verdict, moved, new = DONE, 0, stock
    body, answer = [], []

    if case == "look":
        kind = LOOK
        answer = [("stock", stock), ("lot", txn["lot"])]
    elif case in ("draw_done", "draw_part", "draw_deny", "other", "damaged", "cut"):
        if case == "draw_part":
            want = rng.randint(free + 1, 65535)
            floor = rng.choice((free, rng.randint(0, free)))
            verdict, moved = PART, free
        elif case == "draw_deny":
            want = rng.randint(free + 1, 65535)
            floor = rng.choice((free + 1, rng.randint(free + 1, want)))
            verdict = DENY
        else:
            want = rng.choice((free, rng.randint(1, free)))
            floor = rng.randint(0, want)
            moved = want
        new = stock - moved
        body = nibs(want, 4) + nibs(floor, 4)
        answer = [("moved", moved), ("new", new)]
        if case == "other":
            to = rng.choice([a for a in range(15) if a != me])
    elif case in ("fill_done", "fill_part"):
        kind = FILL
        if case == "fill_part":
            amount = rng.randint(room + 1, 65535)
            verdict, moved = PART, room
        else:
            amount = moved = rng.choice((room, rng.randint(1, room)))
        new = stock + moved
        body = nibs(amount, 4)
        answer = [("moved", moved), ("new", new)]
    elif case in ("note_own", "note_all"):
        kind = NOTE
        data = [rng.randint(0, 255) for _ in range(rng.randint(1, 8))]
        body = [n for b in data for n in nibs(b, 2)]
        if case == "note_all":
            to = 15
    else:
        kind = rng.choice([x for x in range(16) if x not in (LOOK, DRAW, FILL, NOTE)])
        verdict = HUH
        body = [rng.randint(0, 15) for _ in range(2 * rng.randint(0, 8))]

    msg = [to, kind, turn, len(body) // 2] + body
    chk = check_of(90, msg)
    msg += nibs(chk, 2)
    ex = {"case": case, "msg": msg, "stop": None, "reply": None, "sealed": sealed}

    if case == "damaged":
        i = rng.choice([i for i in range(len(msg)) if i != 3])
        msg[i] ^= rng.randint(1, 15)
        ex["want"] = {"event": "damaged"}
    elif case == "cut":
        ex["stop"] = rng.randint(1, len(msg) - 1)           # whole groups before the stop
        ex["want"] = {"event": "cut", "groups": ex["stop"]}
    elif case == "other":
        ex["want"] = {"event": "other", "to": to}
    elif case == "note_all":
        ex["want"] = {"event": "heard", "turn": turn, "data": data}
    else:
        head = [("from", me), ("verdict", verdict), ("turn", turn), ("size", 2 * len(answer))]
        plain = [v for _, v in head] + [n for _, v in answer for n in nibs(v, 4)]
        ex["reply"] = {"head": head, "body": answer, "check": check_of(chk, plain)}
        ex["want"] = {"event": "served", "kind": kind, "turn": turn, "verdict": verdict,
                      "moved": moved if sealed else 0, "stock": new if sealed else stock,
                      "sealed": int(sealed), "data": data}
    return ex


# ---- the controller ----
def put(w, level):
    if level:
        w.release("LINE")
    else:
        w.drive("LINE", 0)


def not_yet(w, k, who, over):
    """Waits until just before the exchange is over and refuses a device whose transact has already returned."""
    yield from w.until(over - GRACE)
    if w.done >= k:
        w.fail("%s: transact returned before the exchange was over" % who)


def send(w, k, who, ex):
    """Sends the message. Returns the tick at which its last edge is on the wire."""
    put(w, 0)
    ex["start"] = w.t + 1
    yield from w.sleep(w.span(468, 480, 492))
    put(w, 1)
    hinge = w.t
    for g, n in enumerate(ex["msg"]):
        if ex["stop"] == g:
            # the first bit slot starts 60 ticks after the hinge edge; it is sent as usual until the stop
            stop = hinge + SLOT + w.span(30, 90, 150)
            for s in range(1, 5):
                at = hinge + SLOT * s + w.span(-6, 0, 6)
                if at >= stop:
                    break
                yield from w.until(at)
                put(w, n >> (4 - s) & 1)
            yield from w.until(stop)
            put(w, 1)
            yield from w.sleep(2)
            return w.trace["LINE"][-1][0]
        for s in range(1, 5):
            yield from w.until(hinge + SLOT * s + w.span(-6, 0, 6))
            put(w, n >> (4 - s) & 1)
        yield from w.until(hinge + 5 * SLOT + w.span(-6, 0, 6))
        put(w, 1 - (n & 1))
        hinge = w.t
    yield from w.until(hinge + SLOT + w.span(-6, 0, 6))
    put(w, 0)
    last = hinge + 2 * SLOT + w.span(-6, 0, 6)
    yield from not_yet(w, k, who, last + 1)
    yield from w.until(last)
    put(w, 1)
    return w.t + 1


def look_at_edges(w, who, hinge, last, what):
    """All edges after a hinge edge up to slot boundary ``last``. Returns boundary -> tick."""
    found = {}
    for t, _ in w.edges("LINE", hinge + 1, hinge + SLOT * last + 31):
        n = max(1, min(last, (t - hinge + SLOT // 2) // SLOT))
        if abs(t - hinge - SLOT * n) > 6 + GRACE:
            w.fail("%s: in %s of the reply an edge came %d ticks after the latest hinge edge, nearest allowed is %d +- 6"
                   % (who, what, t - hinge, SLOT * n))
        if n in found:
            w.fail("%s: extra edges in %s of the reply, %d ticks after the latest hinge edge" % (who, what, t - hinge))
        found[n] = t
    return found


def receive(w, who, ex, end):
    """Receives and judges the reply. Returns the tick of its last edge."""
    rep = ex["reply"]
    fall = yield from w.edge("LINE", "fall", 1500)
    if fall is None:
        w.fail("%s: no reply to a message that must be answered" % who)
    if fall - end > 144 + GRACE:
        w.fail("%s: the reply started after the deadline, %d ticks after the last edge of the message (at most 144)"
               % (who, fall - end))
    if fall - end < 72 - GRACE:
        w.fail("%s: the reply started too early, %d ticks after the last edge of the message (at least 72)"
               % (who, fall - end))
    ex["window"] = [fall, None]
    hinge = yield from w.edge("LINE", "rise", 1500)
    if hinge is None:
        w.fail("%s: the mark of the reply does not end" % who)
    if not 378 - GRACE <= hinge - fall <= 402 + GRACE:
        w.fail("%s: the mark of the reply lasted %d ticks, allowed are 378 to 402" % (who, hinge - fall))

    got = []
    total = 4 + 4 * len(rep["body"]) + 2
    while len(got) < total:
        g = len(got) + 1
        yield from w.until(hinge + 330)
        found = look_at_edges(w, who, hinge, 5, "group %d" % g)
        if 5 not in found:
            w.fail("%s: group %d of the reply has no hinge edge" % (who, g))
        n = 0
        for s in range(1, 5):
            n = 2 * n + w.level_at("LINE", hinge + SLOT * s + 30)
        got.append(n)
        hinge = found[5]
        if g == 4:
            for (name, want), have in zip(rep["head"], got):
                if have != want:
                    w.fail("%s: the field '%s' of the reply is %d, it should be %d" % (who, name, have, want))
    yield from w.until(hinge + 150)
    found = look_at_edges(w, who, hinge, 2, "the tail")
    if 2 not in found or w.level_at("LINE", hinge + 90) != 0 or w.level_at("LINE", hinge + 150) != 1:
        w.fail("%s: the reply does not end with a tail of one low slot after the last hinge slot" % who)
    pos = 4
    for name, want in rep["body"]:
        have = sum(n << (4 * i) for i, n in enumerate(got[pos:pos + 4]))
        pos += 4
        if have != want:
            w.fail("%s: in the body of the reply '%s' is %d, it should be %d" % (who, name, have, want))
    have = got[pos] + 16 * got[pos + 1]
    if have != rep["check"]:
        w.fail("%s: the check of the reply is %d, it should be %d" % (who, have, rep["check"]))
    ex["window"][1] = found[2]
    return found[2]


def label(k, ex):
    text = {
        "look": "LOOK", "draw_done": "DRAW, enough stock", "draw_part": "DRAW, partly possible",
        "draw_deny": "DRAW, floor too high", "fill_done": "FILL, enough room", "fill_part": "FILL, too much",
        "note_own": "NOTE to this device", "note_all": "NOTE to all", "other": "message to another cartridge",
        "damaged": "damaged message", "cut": "message cut off", "unknown": "unknown kind"}[ex["case"]]
    if ex["reply"] is not None and not ex["sealed"]:
        text += ", no nod"
    return "exchange %d (%s)" % (k, text)


def controller(w, txns):
    cases = list(CASES)
    w.rng.shuffle(cases)
    if cases[-1] == "cut":                                  # something must follow a cut
        i = w.rng.randrange(len(cases) - 1)
        cases[-1], cases[i] = cases[i], cases[-1]
    no_nod = without_nod(w.rng)
    for k, txn in enumerate(txns):
        yield from w.begun(k)
        ex = build(w.rng, cases[k], txn, cases[k] not in no_nod)
        who = label(k, ex)
        yield from w.sleep(w.span(100, 240, 600) - 1)
        w.log["ex"].append(ex)
        end = yield from send(w, k, who, ex)
        if ex["case"] == "cut":
            yield from not_yet(w, k, who, end + 360)
            ex["over"] = end + 360
        elif ex["reply"] is None:
            ex["over"] = end
        else:
            last = yield from receive(w, who, ex, end)
            if ex["sealed"]:
                yield from w.until(last + w.span(72, 108, 144) - 1)
                put(w, 0)
                rise = w.t + w.span(108, 120, 132)
                yield from not_yet(w, k, who, rise + 1)
                yield from w.until(rise)
                put(w, 1)
                ex["over"] = w.t + 1
            else:
                yield from not_yet(w, k, who, last + 240)
                ex["over"] = last + 240


def clerk(w, txns):
    """Notes when the user asked for each exchange."""
    for k in range(len(txns)):
        while w.txn < k:
            yield from w.change("*")
        w.log["begun"].append(w.t)


def peers(w, txns):
    w.log["ex"], w.log["begun"] = [], []
    return [clerk(w, txns), controller(w, txns)]


# ---- after the run ----
def check_ready(w, exs):
    if w.trace["RDY"][0][1] != 0:
        raise Fail("RDY must be low after the setup, before the first exchange is prepared")
    rises = [t for t, v in w.edges("RDY") if v]
    falls = [t for t, v in w.edges("RDY") if not v]
    for k, ex in enumerate(exs):
        who = label(k, ex)
        if k >= len(rises):
            raise Fail("%s: RDY did not rise for this exchange" % who)
        if rises[k] < w.log["begun"][k] - GRACE:
            raise Fail("%s: RDY rose before transact was called for this exchange" % who)
        if k and rises[k] < exs[k - 1]["over"] - GRACE:
            raise Fail("%s: RDY rose before the exchange before it was over" % who)
        if k >= len(falls):
            raise Fail("%s: RDY did not fall during the exchange" % who)
        late = falls[k] - ex["start"]
        if late < -GRACE:
            raise Fail("%s: RDY fell before the exchange had started" % who)
        if late > 300 + GRACE:
            raise Fail("%s: RDY fell %d ticks after the first edge of the exchange, allowed are 300" % (who, late))
    if len(rises) > len(exs):
        raise Fail("RDY rose again after the last exchange")


def check_pulls(w, exs):
    """The device may pull LINE only inside its replies."""
    drives = w.drives["LINE"]
    for i, (t, v) in enumerate(drives):
        if v != 0:
            continue
        end = drives[i + 1][0] if i + 1 < len(drives) else 1 << 60
        if any(ex.get("window") and ex["window"][0] <= t and end <= ex["window"][1] for ex in exs):
            continue
        k = max((k for k, ex in enumerate(exs) if ex["start"] <= t), default=None)
        if k is None:
            raise Fail("the device pulled LINE low before the first exchange")
        who = label(k, exs[k])
        if exs[k]["case"] in SILENT:
            raise Fail("%s: the device pulled LINE low, but this message must stay unanswered" % who)
        raise Fail("%s: the device pulled LINE low outside its reply" % who)


def check(w, txns, replies):
    exs = w.log["ex"]
    for k in range(len(txns)):
        if k >= len(exs):
            raise Fail("exchange %d did not take place: the device was not ready for it" % k)
        if "over" not in exs[k]:
            raise Fail("%s: transact returned before the exchange was over" % label(k, exs[k]))
    check_ready(w, exs)
    check_pulls(w, exs)
    if len(replies) != len(txns):
        raise Fail("transact returned %d times for %d exchanges" % (len(replies), len(txns)))
    for k, (ex, have) in enumerate(zip(exs, replies)):
        who, want = label(k, ex), ex["want"]
        if not isinstance(have, dict):
            raise Fail("%s: transact returned %r, it should be a dict" % (who, have))
        if have.get("event") != want["event"]:
            raise Fail("%s: transact returned the event %r, it should be %r" % (who, have.get("event"), want["event"]))
        if set(have) != set(want):
            raise Fail("%s: transact returned the keys %s, they should be %s"
                       % (who, sorted(map(str, have)), sorted(want)))
        for key, value in want.items():
            if have[key] != value:
                raise Fail("%s: transact returned '%s' = %r, it should be %r" % (who, key, have[key], value))
