"""Test of the Hearthline protocol: plays the kiln controller."""
from wires import Fail  # noqa: F401  (raised through World.fail)

WIRES = {"LINE": "bidir0", "READY": "out"}
IDLE = {}
READY = "READY"
MAX_TICKS = 1_200_000
TAIL = 3000

GRACE = 2
GIVE_UP = 40_000            # 12 of these leave more than half of MAX_TICKS for the exchanges and pauses
READ, SET, NUDGE, SURVEY = range(4)
DONE, LIMITED, REFUSED = range(3)
SIZE = {READ: 3, SET: 4, NUDGE: 3, SURVEY: 4}       # data bytes of a request
ALWAYS = ("read", "set_refused", "nudge_low", "nudge_high", "survey",
          "foreign", "bad_seam", "bad_guard", "bad_close", "broken")
# Every run accepts one SET and one NUDGE inside the limits: one of them with a reply, the other as a broadcast.
PAIRS = (("set_ok", "broadcast_nudge"), ("nudge_ok", "broadcast_set"))
ANSWERED = ("read", "set_ok", "set_refused", "nudge_ok", "nudge_low", "nudge_high", "survey")
BROADCAST = ("broadcast_set", "broadcast_nudge")


# ---- coding ----
def parity(x):
    return bin(x).count("1") & 1


def encode(data, request, seam_xor=0):
    """Cells [a, b] of a message."""
    seam = seam_xor
    for i, x in enumerate(data):
        r = i % 8
        seam ^= ((x << r) | (x >> (8 - r))) & 0xFF
    p1, p0 = (1, 0) if request else (0, 1)
    cells, k1 = [], 0
    for x in list(data) + [seam]:
        for s in (6, 4, 2, 0):
            cells.append([x >> (s + 1) & 1, x >> s & 1])
        p1, p0 = parity(x & 0xDB) ^ p0, parity(x & 0x6D) ^ p1
        cells.append([p1, p0])
        k1 ^= p1 ^ p0
    ones = sum(a + b for a, b in cells) + k1
    total = len(cells) + 1
    cells.append([k1, (ones + total + 1) & 1])
    return cells


def byte_at(cells, i):
    x = 0
    for a, b in cells[5 * i:5 * i + 4]:
        x = x << 2 | a << 1 | b
    return x


# ---- the user's side ----
def transactions(rng):
    low = [True] * 6 + [False] * 6
    rng.shuffle(low)
    txns = []
    for near_zero in low:
        ceiling = rng.randint(2000, 60000)
        setpoint = rng.randint(0, 100) if near_zero else ceiling - rng.randint(0, 100)
        txns.append({"address": rng.randint(0, 62), "readings": rng.sample(range(65536), 4),
                     "setpoint": setpoint, "ceiling": ceiling})
    return txns


# ---- the controller's plan ----
def make_plan(rng, txns):
    cases = list(ALWAYS + rng.choice(PAIRS))
    while True:
        rng.shuffle(cases)
        low, high = txns[cases.index("nudge_low")], txns[cases.index("nudge_high")]
        if cases[-1] in ANSWERED and low["setpoint"] <= 100 and high["ceiling"] - high["setpoint"] <= 100:
            break
    return [make_request(rng, c, t) for c, t in zip(cases, txns)]


def make_request(rng, case, txn):
    own, sp, top = txn["address"], txn["setpoint"], txn["ceiling"]
    address, ticket = own, rng.randint(0, 255)
    kind = {"read": READ, "set_ok": SET, "set_refused": SET, "nudge_ok": NUDGE, "nudge_low": NUDGE,
            "nudge_high": NUDGE, "survey": SURVEY, "broadcast_set": SET, "broadcast_nudge": NUDGE}.get(case)
    if kind is None:
        kind = rng.randint(0, 3)
    if kind == READ:
        arg = rng.randint(0, 3)
    elif kind == SET:
        if case == "set_refused":
            arg = rng.choice([top + 1, rng.randint(top + 1, 65535)])
        else:
            arg = rng.choice([top, rng.randint(0, top), rng.randint(0, top)])
    elif kind == NUDGE:
        if case == "nudge_low":
            arg = rng.randint(-128, -sp - 1)
        elif case == "nudge_high":
            arg = rng.randint(top - sp + 1, 127)
        else:
            arg = rng.choice([x for x in range(max(-128, -sp), min(127, top - sp) + 1) if x])
    else:
        arg = sorted(txn["readings"])[rng.randint(1, 3)]
    if case in BROADCAST:
        address = 63
    elif case in ("foreign", "bad_seam"):           # damage must be noticed before the foreign address
        address = rng.choice([a for a in (own ^ 1 << b for b in range(6)) if a != 63])

    data = [kind << 6 | address, ticket]
    data += [arg & 0xFF] if SIZE[kind] == 3 else [arg >> 8, arg & 0xFF]
    cells = encode(data, True, rng.randint(1, 255) if case == "bad_seam" else 0)
    total = len(cells)
    stop = None
    if case == "bad_guard":                          # only g1, only g0 or only k1 is wrong, all else is right
        bit = rng.randint(0, 2)
        if bit == 2:                                # k0 goes with k1, so that the number of ones still fits
            cells[-1] = [1 - cells[-1][0], 1 - cells[-1][1]]
        else:                                       # the same bit of two guard pairs: k1 and k0 still fit
            for i in rng.sample(range(4, total - 1, 5), 2):
                cells[i][bit] ^= 1
    elif case == "bad_close":                        # only k0 is wrong, so the closing edge rises
        cells[-1][1] ^= 1
    elif case == "broken":
        stop = rng.randint(6, total - 2)

    ret = {"event": "damaged", "type": None, "ticket": None, "argument": None, "setpoint": sp}
    reply = None
    if case == "foreign":
        ret["event"] = "foreign"
    elif case in ANSWERED or case in BROADCAST:
        outcome, value, after, mask = carry_out(kind, arg, txn)
        ret = {"event": "answered" if case in ANSWERED else "broadcast", "type": kind, "ticket": ticket,
               "argument": arg, "setpoint": after}
        if case in ANSWERED:
            reply = [outcome << 6 | own, ticket] + ([mask] if kind == SURVEY else []) + [value >> 8, value & 0xFF]
    return {"case": case, "kind": kind, "cells": cells, "stop": stop, "ret": ret, "reply": reply}


def carry_out(kind, arg, txn):
    """outcome, value, setpoint afterwards, mask"""
    sp, top, readings = txn["setpoint"], txn["ceiling"], txn["readings"]
    if kind == READ:
        return DONE, readings[arg], sp, 0
    if kind == SET:
        return (DONE, arg, arg, 0) if arg <= top else (REFUSED, top, sp, 0)
    if kind == NUDGE:
        new = min(max(sp + arg, 0), top)
        return (DONE if new == sp + arg else LIMITED), new, new, 0
    return DONE, max(readings), sp, sum(1 << i for i, r in enumerate(readings) if r >= arg)


# ---- the wires ----
def peers(w, txns):
    w.log.update(plan=make_plan(w.rng, txns), begin={}, start={}, end={}, close={}, reply={}, release={},
                 returned={}, finished=0)
    return [watcher(w, txns), controller(w, txns), returns(w, txns)]


def returns(w, txns):
    """Notes when transact returned, at most 4 ticks late once the request has started."""
    for k in range(len(txns)):
        while w.done < k:
            yield from w.sleep(4 if k in w.log["start"] else 50)
        w.log["returned"][k] = w.t


def watcher(w, txns):
    for k in range(len(txns)):
        while w.txn < k:
            yield from w.change("*")
        w.log["begin"][k] = w.t
        if (yield from w.wait("READY", 1, GIVE_UP)) is None:
            w.fail(f"exchange {k}: READY did not go high within {GIVE_UP} ticks after transact was called")


def send(w, req):
    """Sends the request. Returns when the peer has let go of LINE."""
    level = 1
    w.drive("LINE", 1)
    at = w.t + w.span(352, 360, 368)
    yield from w.until(at)
    w.drive("LINE", 0)
    level = 0
    at += w.span(112, 120, 128)
    yield from w.until(at)
    for i, (a, b) in enumerate(req["cells"]):
        if i == req["stop"]:
            w.release("LINE")
            yield from w.sleep(10)
            return
        level ^= 1
        w.drive("LINE", level)
        ta, tb, tn = w.span(52, 60, 68), w.span(112, 120, 128), w.span(172, 180, 188)
        if a:
            yield from w.until(at + ta)
            level ^= 1
            w.drive("LINE", level)
        if b:
            yield from w.until(at + tb)
            level ^= 1
            w.drive("LINE", level)
        at += tn
        yield from w.until(at)
    level ^= 1
    w.drive("LINE", level)
    if level:
        yield from w.sleep(w.span(112, 120, 128))
        w.drive("LINE", 0)
    yield from w.sleep(w.span(20, 60, 100))
    w.release("LINE")


def controller(w, txns):
    log = w.log
    for k in range(len(txns)):
        req = log["plan"][k]
        yield from w.begun(k)
        yield from w.sleep(w.span(100, 300, 1000))
        if w.txn > k:
            w.fail(f"exchange {k}: transact returned before the exchange took place")
        if not w.level("READY"):
            w.fail(f"exchange {k}: READY went low before the first edge of the request")
        if w.level("LINE"):
            w.fail(f"exchange {k}: the device drives LINE high before the request")
        log["start"][k] = w.t + 1
        yield from send(w, req)
        end = log["end"][k] = w.edges("LINE", log["start"][k])[-1][0]
        if req["reply"] is None:
            if (yield from w.edge("LINE", "any", 1500)) is not None:
                w.fail(f"exchange {k}: the device sent something after a {req['ret']['event']} request, "
                       "which must not be answered")
        else:
            t = yield from w.edge("LINE", "rise", 1500)
            if t is None:
                w.fail(f"exchange {k}: no reply to an intact request to the device's own address")
            if not 160 - GRACE <= t - end <= 480 + GRACE:
                w.fail(f"exchange {k}: reply start {t - end} ticks after the closing edge of the request, "
                       "allowed are 160 to 480")
            edges = [(t, 1)]
            while (yield from w.edge("LINE", "any", 400)) is not None:
                edges.append((w.t, w.level("LINE")))
                if len(edges) > 120:
                    w.fail(f"exchange {k}: the reply does not end")
            log["reply"][k], log["close"][k] = t, edges[-1][0]
            judge_reply(w, k, req, edges)
        log["finished"] = k + 1


def judge_reply(w, k, req, edges):
    who = f"exchange {k}: "
    if len(edges) < 4:
        w.fail(who + "the reply has no complete flare and cells")
    times = [t for t, _ in edges]
    for what, got, nominal in (("high", times[1] - times[0], 240), ("low", times[2] - times[1], 120)):
        if abs(got - nominal) > 8 + GRACE:
            w.fail(who + f"flare of the reply is {what} for {got} ticks, allowed are {nominal - 8} to {nominal + 8}")
    cells, opening, cell, inside = [], times[2], [0, 0], False
    for t in times[3:]:
        off = t - opening
        slot = next((s for s in (1, 2, 3) if abs(off - 60 * s) <= 8 + GRACE), None)
        if slot is None:
            w.fail(who + f"reply cell {len(cells)} has an edge {off} ticks into a cell, "
                   "allowed are 60, 120 and 180, each within 8")
        inside = slot < 3
        if inside:
            cell[slot - 1] = 1
        else:
            cells.append(cell)
            opening, cell = t, [0, 0]
    if inside:
        w.fail(who + f"the reply stops inside cell {len(cells)}, without a closing edge")
    data = req["reply"]
    want = encode(data, False)
    if len(cells) != len(want):
        w.fail(who + f"the reply has {len(cells)} cells, expected {len(want)}")
    names = ["outcome and address", "ticket"] + (["mask"] if len(data) == 5 else [])
    names += ["value, high byte", "value, low byte"]
    for i, name in enumerate(names):
        got = byte_at(cells, i)
        if got != data[i]:
            w.fail(who + f"reply byte {i} ({name}) is 0x{got:02X}, expected 0x{data[i]:02X}")
    n = len(data)
    if byte_at(cells, n) != byte_at(want, n):
        w.fail(who + f"seam of the reply is 0x{byte_at(cells, n):02X}, expected 0x{byte_at(want, n):02X}")
    for i in range(n + 1):
        if cells[5 * i + 4] != want[5 * i + 4]:
            w.fail(who + f"guard pair of reply byte {i} is {cells[5 * i + 4]}, expected {want[5 * i + 4]}")
    if cells[-1] != want[-1]:
        w.fail(who + f"knot of the reply is {cells[-1]}, expected {want[-1]}")
    if edges[-1][1]:
        w.fail(who + "LINE does not end low after the reply")


# ---- afterwards ----
def check(w, txns, replies):
    log, n = w.log, len(txns)
    if log["finished"] < n:
        w.fail(f"exchange {log['finished']}: did not take place completely before the end of the run")
    check_ready(w, n)
    check_line(w, n)
    for k in range(n):
        if k in log["reply"]:
            over, what = log["release"].get(k, log["close"][k]), "the device let go of LINE"
        else:
            over, what = log["end"][k] + 300, "LINE had been low for 300 ticks after the request"
        if log["returned"].get(k, over) < over - GRACE:
            w.fail(f"exchange {k}: transact returned before the exchange was over, "
                   f"{over - log['returned'][k]} ticks before {what}")
    if len(replies) != n:
        w.fail(f"{len(replies)} results for {n} exchanges")
    for k in range(n):
        want, got = log["plan"][k]["ret"], replies[k]
        if not isinstance(got, dict):
            w.fail(f"exchange {k}: transact returned {got!r}, expected a dict")
        if set(got) != set(want):
            w.fail(f"exchange {k}: transact returned the keys {list(got)}, expected {list(want)}")
        for key in want:
            if got[key] != want[key]:
                w.fail(f"exchange {k}: transact returned {got[key]!r} for {key!r}, expected {want[key]!r}")


def check_ready(w, n):
    log = w.log
    if w.trace["READY"][0][1]:
        w.fail("READY is high after the setup, before transact was called")
    if w.edges("READY", 0, log["begin"][0] - GRACE):
        w.fail("READY changed before transact was called for exchange 0")
    for k in range(n):
        t0 = log["begin"][k] - GRACE
        t1 = log["begin"][k + 1] - GRACE if k + 1 < n else 1 << 60
        edges = w.edges("READY", t0, t1)
        if [v for _, v in edges] != [1, 0]:
            w.fail(f"exchange {k}: READY must rise once and fall once between this call of transact and the next, "
                   f"but its new levels were {[v for _, v in edges]}")
        late = edges[1][0] - log["start"][k]
        if late < 0:
            w.fail(f"exchange {k}: READY went low before the first edge of the request")
        if late > 400 + GRACE:
            w.fail(f"exchange {k}: READY went low {late} ticks after the first edge of the request, at most 400 allowed")


def check_line(w, n):
    log = w.log
    episodes, since = [], None
    for t, d in w.drives["LINE"]:
        if d is None:
            if since is not None:
                episodes.append((since, t))
            since = None
        elif since is None:
            since = t
    if since is not None:
        episodes.append((since, None))
    answered = sorted(log["reply"])
    for t0, t1 in episodes:
        k = max((j for j in range(n) if log["start"][j] <= t0), default=None)
        if k is None:
            w.fail("the device drives LINE before the first request")
        if k not in answered:
            w.fail(f"exchange {k}: the device drives LINE although this request must not be answered")
        if t0 > log["reply"][k]:
            w.fail(f"exchange {k}: the device drives LINE again, or with a break, in or after its reply")
        if t0 - log["end"][k] < 120 - GRACE:
            w.fail(f"exchange {k}: the device drives LINE {t0 - log['end'][k]} ticks after the closing edge "
                   "of the request, at least 120 required")
        if t1 is None:
            w.fail(f"exchange {k}: the device never let go of LINE after its reply")
        log["release"][k] = t1
        held = t1 - log["close"][k]
        if not 20 - GRACE <= held <= 100 + GRACE:
            w.fail(f"exchange {k}: the device let go of LINE {held} ticks after the closing edge of its reply, "
                   "allowed are 20 to 100")
