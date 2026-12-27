"""Cellarwalk: the analyser's side of the link, and the verdict on the cartridge."""

WIRES = {"HEEL": "in", "XA": "in", "XB": "in",
         "TOE": "out", "YA": "out", "YB": "out", "SLIP": "out", "RDY": "out"}
IDLE = {"HEEL": 0, "XA": 0, "XB": 0}
READY = "RDY"
MAX_TICKS = 1_100_000
TAIL = 3000

G = 2                                       # grace on every limit
RING = ((0, 0), (1, 0), (1, 1), (0, 1))     # position -> lane A, lane B
GIVE_UP = 50_000                            # COUNT times this, and all exchanges, must fit into MAX_TICKS

ORDINARY = ["gauge", "gauge_sealed", "sealed_empty", "full", "part", "dry", "zero", "sealed", "stamp"]
BROKEN = ["stop", "balk", "stop_reply"]
COUNT = len(ORDINARY) + len(BROKEN)


# ---------------------------------------------------------------- data

def transactions(rng):
    out = []
    for _ in range(COUNT):
        floor = rng.randint(10, 60)
        wells = [0, 1, 2, 3]
        rng.shuffle(wells)
        stock = [0] * 4
        stock[wells[0]] = rng.randint(floor + 5, 255)       # open, something to draw
        stock[wells[1]] = rng.randint(0, floor)             # open, nothing to draw
        stock[wells[2]] = rng.randint(floor + 5, 255)       # sealed, something in it
        stock[wells[3]] = rng.randint(0, floor)             # sealed, nothing to draw
        sealed = 1 << wells[2] | 1 << wells[3]
        out.append({"stock": stock, "floor": floor, "sealed": sealed, "warmth": rng.randint(0, 3)})
    return out


def number(v):
    return [v >> s & 3 for s in (0, 2, 4, 6)]


def decide(txn, kind, well, amount):
    """verdict, granted"""
    free = max(0, txn["stock"][well] - txn["floor"])
    if txn["sealed"] >> well & 1:
        return 3, 0
    if kind == 0:
        return (0 if free else 2), 0
    if amount <= free:
        return 0, amount
    return (1, free) if free else (2, 0)


def plan(rng, txn, case, odd, cut_kind, zero_empty):
    """What the peer does in one exchange, and what must come of it.

    odd: the peer stops after an odd number of strides in "stop", and in "stop_reply" so that TOE is then at the
    other level: every run has a lapse with TOE high and one with TOE low.
    cut_kind: kind of the message in "stop_reply"; "sealed_empty" has the other one. Both name a sealed well with
    nothing to draw, and the verdict is read even in a reply that is cut short.
    zero_empty: every run has two DRAWs from sealed wells, one with something in it ("sealed") and one with nothing to
    draw. One of them asks for amount 0: the second if zero_empty is 1, else the first.
    """
    free = [max(0, s - txn["floor"]) for s in txn["stock"]]
    shut = [i for i in range(4) if txn["sealed"] >> i & 1]
    rich = [i for i in range(4) if i not in shut and 5 <= free[i] <= 250]
    dry = [i for i in range(4) if i not in shut and free[i] == 0]
    shut_full = [i for i in shut if free[i] >= 5]
    shut_empty = [i for i in shut if free[i] == 0]
    p = {"case": case, "stop": None, "stop_reply": None, "reply": []}
    if case == "balk":
        p.update(digits=[3], returns={"end": "balked"})
        return p

    kind, well, amount = 1, rng.choice(rich), 0
    if case == "gauge":
        kind, well = 0, rng.choice([rng.choice(rich), rng.choice(dry)])
    elif case == "gauge_sealed":
        kind, well = 0, rng.choice(shut_full)
    elif case in ("sealed_empty", "stop_reply"):
        kind = cut_kind if case == "stop_reply" else 1 - cut_kind
        well = rng.choice(shut_empty)
        amount = 0 if zero_empty else rng.randint(1, 255)
    elif case == "full":
        amount = rng.choice([free[well], rng.randint(1, free[well] - 1)])
    elif case == "zero":
        well = rng.choice(dry)
    elif case == "part":
        amount = rng.randint(free[well] + 1, 255)
    elif case == "dry":
        well = rng.choice(dry)
        amount = rng.randint(1, 255)
    elif case == "sealed":
        well = rng.choice(shut_full)
        amount = rng.choice([rng.randint(1, free[well]), rng.randint(free[well] + 1, 255)]) if zero_empty else 0
    elif case == "stamp":
        kind = 2
    elif case == "stop":
        kind = rng.choice([1, 2])
        amount = rng.randint(0, 255)

    if kind == 2:
        stamp = [rng.randint(0, 255) for _ in range(rng.randint(1, 4))]
        digits = [2, len(stamp) - 1]
        for b in stamp:
            digits += number(b)
        p["returns"] = {"end": "stored", "kind": 2, "stamp": stamp}
    else:
        verdict, granted = decide(txn, kind, well, amount)
        have = txn["stock"][well]
        if kind == 0:
            digits = [0, well]
            p["reply"] = [verdict, txn["warmth"]] + number(have)
            p["returns"] = {"end": "answered", "kind": 0, "well": well, "verdict": verdict}
        else:
            digits = [1, well] + number(amount)
            p["reply"] = [verdict, txn["warmth"]] + number(granted) + number(have - granted)
            p["returns"] = {"end": "answered", "kind": 1, "well": well, "amount": amount,
                            "verdict": verdict, "granted": granted}
    p["digits"] = digits

    if case == "stop":
        p["stop"] = rng.choice(range(1 if odd else 2, len(digits), 2))
        p["returns"] = {"end": "lapsed", "heard": p["stop"]}
    elif case == "stop_reply":              # TOE is high after reply strides 1, 3, 5..., thus with 0, 2, 4... followed
        p["stop_reply"] = rng.choice(range(1 if odd else 0, len(p["reply"]), 2))
        p["returns"] = {"end": "unheard", "kind": kind, "followed": p["stop_reply"]}
    return p


# ---------------------------------------------------------------- the peer

def peers(w, txns):
    order = list(ORDINARY)
    w.rng.shuffle(order)
    last = order.pop()                      # a broken exchange always has another one after it
    order += BROKEN
    w.rng.shuffle(order)
    order.append(last)
    odd, cut_kind, zero_empty = (w.rng.randint(0, 1) for _ in range(3))
    w.log["plans"] = [plan(w.rng, t, c, odd, cut_kind, zero_empty) for t, c in zip(txns, order)]
    w.log["begin"], w.log["x"], w.log["finished"] = {}, [], 0
    return [analyser(w), patience(w, len(txns))]


def patience(w, n):
    """Notes when each exchange was asked for and gives up on a device that never gets ready."""
    for k in range(n):
        while w.txn < k:
            yield ("c", ("*",), None)
        w.log["begin"][k] = w.t
        if (yield from w.wait("RDY", 1, GIVE_UP + G)) is None:
            w.fail(f"exchange {k}: RDY did not rise within {GIVE_UP} ticks after transact was called")


def analyser(w):
    for k, p in enumerate(w.log["plans"]):
        x = {"first": None, "last_heel": None, "toe": [], "strides": [], "slip": None, "slip_end": None}
        w.log["x"].append(x)
        yield from w.begun(k)
        yield from exchange(w, k, p, x)
        yield from w.until(x["first"] + 240 + G + 3)
        falls = [t for t, v in w.edges("RDY", x["first"]) if v == 0]
        if not falls or falls[0] > x["first"] + 240 + G:
            w.fail(f"exchange {k}: RDY did not fall within 240 ticks after the first HEEL edge")
        w.log["finished"] = k + 1


def go_home(w):
    yield from w.sleep(w.span(20, 60, 200))
    w.drive("XA", 0)
    w.drive("XB", 0)


def still(w, k, toe):
    if w.level("SLIP"):
        w.fail(f"exchange {k}: SLIP rose although the peer had kept all its times")
    if w.level("TOE") != toe:
        w.fail(f"exchange {k}: TOE changed again before HEEL had changed")


def exchange(w, k, p, x):
    pos = level = 0
    base = w.t                              # the edge from which the next HEEL edge is timed
    for i, digit in enumerate(p["digits"]):
        new = (pos + digit + 1) % 4
        if p["stop"] == i:
            if w.rng.randint(0, 1):         # stop with the lanes already set
                yield from w.sleep(w.span(20, 60, 200))
                still(w, k, level)
                w.drive("XA", RING[new][0])
                w.drive("XB", RING[new][1])
            yield from lapse(w, k, x, base)
            return
        gap = w.span(100, 400, 2000) if i == 0 else w.span(40, 100, 400)
        early = min(w.span(20, 40, 200), gap - 8)
        yield from w.until(base + gap - early - 1)
        w.drive("XA", RING[new][0])
        w.drive("XB", RING[new][1])
        yield from w.until(base + gap - 1)
        still(w, k, level)
        pos, level = new, level ^ 1
        w.drive("HEEL", level)
        h = w.t + 1
        if i == 0:
            x["first"] = h
        x["last_heel"] = h
        name = yield from w.change(("TOE", "SLIP"), h + 240 + G - w.t)
        if p["case"] == "balk":
            if name is None:
                w.fail(f"exchange {k}: SLIP did not rise within 240 ticks after a first digit of 3")
            if w.level("TOE"):
                w.fail(f"exchange {k}: TOE followed a first digit of 3, which must be balked at with SLIP")
            yield from recover(w, k, x)
            return
        if name is None:
            w.fail(f"exchange {k}: TOE did not follow message stride {i + 1} within 240 ticks")
        if w.level("SLIP"):
            w.fail(f"exchange {k}: SLIP rose at message stride {i + 1}, which was in order")
        base = w.t
        x["toe"].append(base)

    w.add_peer(go_home(w))
    if not p["reply"]:
        if (yield from w.change(("TOE", "YA", "YB", "SLIP"), 900)) is not None:
            w.fail(f"exchange {k}: the device did something after a STAMP; a STAMP must not be answered")
        return

    pos, got = 0, x["last_heel"]
    for j, digit in enumerate(p["reply"]):
        limit = 300 if j else 480
        name = yield from w.change(("TOE", "SLIP"), got + limit + G - w.t)
        if name is None:
            if j == 0:
                w.fail(f"exchange {k}: the reply did not start within 480 ticks after the last HEEL edge of the message")
            w.fail(f"exchange {k}: reply stride {j + 1} did not come within 300 ticks after the HEEL edge before it")
        if w.level("SLIP"):
            w.fail(f"exchange {k}: SLIP rose where reply stride {j + 1} was due")
        t = w.t
        if t - (got if j else base) < 40 - G:
            w.fail(f"exchange {k}: reply stride {j + 1} came less than 40 ticks after the "
                   + ("HEEL edge before it" if j else "last TOE edge of the message"))
        new = RING.index((w.level("YA"), w.level("YB")))
        seen = (new - pos - 1) % 4
        if seen != digit:
            w.fail(f"exchange {k}: wrong reply digit in stride {j + 1}: {seen} instead of {digit}")
        pos, level = new, level ^ 1
        x["toe"].append(t)
        x["strides"].append([t, None])
        if p["stop_reply"] == j:
            yield from lapse(w, k, x, t)
            return
        yield from w.until(t + w.span(40, 100, 400) - 1)
        still(w, k, level)
        w.drive("HEEL", level)
        got = w.t + 1
        x["strides"][-1][1] = got
    if (yield from w.change(("TOE", "SLIP"), 600)) is not None:
        w.fail(f"exchange {k}: TOE or SLIP changed after the last reply stride")


def lapse(w, k, x, since):
    """The peer has stopped. ``since``: the device's last TOE edge."""
    toe = w.level("TOE")
    name = yield from w.change(("TOE", "SLIP"), since + 1320 + G - w.t)
    if name is None:
        w.fail(f"exchange {k}: SLIP did not rise within 1320 ticks after the last TOE edge when the peer had stopped")
    if (yield from w.wait("SLIP", 1, G)) is None:
        w.fail(f"exchange {k}: TOE changed although HEEL had stopped at level {w.level('HEEL')} and TOE was {toe}")
    if w.t - since < 1080 - G:
        w.fail(f"exchange {k}: SLIP rose too early, {w.t - since} ticks after the last TOE edge instead of 1080 to 1320")
    yield from recover(w, k, x)


def recover(w, k, x):
    """SLIP has just risen: go to rest and watch the device do the same."""
    s = rest = x["slip"] = w.t
    todo = sorted((s + w.span(40, 150, 400), n) for n in ("HEEL", "XA", "XB") if w.level(n))
    for t, n in todo:
        yield from w.until(t)
        if not w.level("SLIP"):
            w.fail(f"exchange {k}: SLIP fell before HEEL, XA and XB were all 0")
        w.drive(n, 0)
        rest = w.t + 1
    if (yield from w.wait("SLIP", 0, rest + 300 + G - w.t)) is None:
        w.fail(f"exchange {k}: SLIP did not fall within 300 ticks after the peer's wires were at rest")
    if w.t - rest < 100 - G:
        w.fail(f"exchange {k}: SLIP fell less than 100 ticks after it rose or the peer's wires came to rest")
    x["slip_end"] = w.t
    for n in ("TOE", "YA", "YB"):
        if w.level_at(n, s + 40 + G):
            w.fail(f"exchange {k}: {n} was not 0 within 40 ticks after SLIP rose")


# ---------------------------------------------------------------- the verdict

def where(w, tick):
    """Number of the exchange to which a tick belongs."""
    k = 0
    for i, x in enumerate(w.log["x"]):
        if x["first"] is not None and x["first"] <= tick:
            k = i
    return k


def check(w, txns, replies):
    log, n = w.log, len(txns)
    if log["finished"] < n:
        w.fail(f"exchange {log['finished']} never took place on the wires or was not finished")
    if len(replies) != n:
        w.fail(f"transact returned {len(replies)} times instead of {n}")
    for name, kind in WIRES.items():
        if kind == "out" and w.trace[name][0][1]:
            w.fail(f"{name} was not at its idle level 0 after setup")
    check_rdy(w, n)
    check_steps(w)
    for name in ("YA", "YB"):
        check_lane(w, name)
    for k, p in enumerate(log["plans"]):
        if replies[k] != p["returns"]:
            w.fail(f"exchange {k}: transact returned {replies[k]!r} instead of {p['returns']!r}")


def check_rdy(w, n):
    edges = w.edges("RDY")
    for k in range(n):
        pair = edges[2 * k:2 * k + 2]
        if len(pair) < 2:
            w.fail(f"exchange {k}: RDY did not rise and fall once")
        first = w.log["x"][k]["first"]
        if pair[0][0] < w.log["begin"][k] - G:
            w.fail(f"exchange {k}: RDY rose before transact was called")
        if pair[1][0] < first:
            w.fail(f"exchange {k}: RDY fell before the first HEEL edge")
        if pair[1][0] > first + 240 + G:
            w.fail(f"exchange {k}: RDY did not fall within 240 ticks after the first HEEL edge")
    if len(edges) > 2 * n:
        w.fail(f"RDY changed {len(edges)} times in {n} exchanges instead of twice in each")


def check_steps(w):
    good_toe, good_slip, falls = set(), set(), []
    for x in w.log["x"]:
        good_toe.update(x["toe"])
        if x["slip"] is not None:
            good_slip.update((x["slip"], x["slip_end"]))
            falls.append((x["slip"] - G, x["slip"] + 40 + G))
    for t, v in w.edges("SLIP"):
        if t not in good_slip:
            w.fail(f"exchange {where(w, t)}: SLIP changed when nothing called for it")
    used = set()
    for t, v in w.edges("TOE"):
        if t in good_toe:
            continue
        slot = next((f for f in falls if f[0] <= t <= f[1]), None)
        if slot is None or v or slot in used:
            w.fail(f"exchange {where(w, t)}: TOE changed when nothing called for it")
        used.add(slot)


def check_lane(w, name):
    windows = []                            # (first tick, last tick) in which the lane may change once
    for k, x in enumerate(w.log["x"]):
        before = x["last_heel"]
        for t, h in x["strides"]:
            windows.append((before + 1, t - 20 + G))
            before = h
        if x["strides"] and before is not None:
            windows.append((before + 1, before + 240 + G))
            if w.level_at(name, before + 240 + G):
                w.fail(f"exchange {k}: {name} was not back at 0 within 240 ticks after the last HEEL edge")
        if x["slip"] is not None:
            windows.append((x["slip"] - G, x["slip"] + 40 + G))
    used = set()
    for t, v in w.edges(name):
        slot = next((s for s in windows if s[0] <= t <= s[1]), None)
        if slot is None:
            k = where(w, t)
            if any(a - 20 + G < t and (h is None or t <= h) for a, h in w.log["x"][k]["strides"]):
                w.fail(f"exchange {k}: {name} was not stable from 20 ticks before a TOE edge until HEEL followed")
            w.fail(f"exchange {k}: {name} changed when no reply stride called for it")
        if slot in used:
            w.fail(f"exchange {where(w, t)}: {name} changed more than once for one stride")
        used.add(slot)
