"""Test for STOWAGE: plays the magazine and judges the head (the device)."""
from wires import Fail  # noqa: F401  (raised through w.fail)

WIRES = {"SEAT": "out", "REQ": "out", "ACK": "in", "L0": "bidir0", "L1": "bidir0", "M": "bidir0"}
IDLE = {"ACK": 0}
READY = None
MAX_TICKS = 1_200_000
TAIL = 3000

LANES = ("L0", "L1", "M")
G = 2                   # grace in ticks
GIVE_UP = 100_000       # longest wait for the start of an exchange

BARE, STOCK, BUSY, SHUT = 0, 1, 2, 3
LEAVE, TAKE, AGAIN = 0, 1, 2

# Every run has each case once. "mute" means that the magazine stops answering.
CASES = (
    "taken",            # amount between least and want: complete
    "mute_receipt",     # at least one BUSY, then more than want: mute in the RECEIPT
    "mute_take",        # amount == least and grade == worst: mute in the TAKE
    "short",            # amount just below least  } the LEAVE of one of these two,
    "poor",             # grade worse than worst   } drawn at random, is not acknowledged
    "busy_out",         # patience >= 1, used up                                   } the same
    "busy_none",        # patience 0: the first BUSY must be answered with LEAVE   } for these two
    "bare",
    "shut",
    "mute_early",       # mute in the CALL or in the first REPLY
    "mute_reply",       # mute in a REPLY after at least one acknowledged AGAIN
    "mute_again",       # one of the AGAINs is not acknowledged
)


# ---- coding ----
def digits(n):
    out = [n & 3]
    n >>= 2
    while n:
        out.append(n & 3)
        n >>= 2
    return out


def encode(fields):
    """Fields of one message -> list of (g, M)."""
    out, g = [], 0
    for f in fields:
        ds = digits(f)
        for j, x in enumerate(ds):
            g = (x + g + 1) % 4
            out.append((g, int(j == len(ds) - 1)))
    return out


# ---- what is asked, and what the magazine will do ----
def transactions(rng):
    n = len(CASES)
    bays = [0, 63] + [rng.randint(0, 63) for _ in range(n - 2)]
    wants = [1, 4095]
    while len(wants) < n:
        b = rng.randint(3, 12)
        wants.append(rng.randint(1 << (b - 1), (1 << b) - 1))
    patience = [0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3]
    for x in (bays, wants, patience):
        rng.shuffle(x)
    return [{"bay": bays[k], "want": wants[k], "least": rng.randint(1, wants[k]),
             "worst": rng.randint(0, 2), "patience": patience[k]} for k in range(n)]


def fits(case, txn):
    if case == "mute_receipt":
        return txn["want"] < 4095 and txn["patience"] >= 1
    if case == "taken":
        return txn["want"] - txn["least"] >= 2
    if case == "mute_take":
        return txn["least"] < txn["want"]
    if case in ("busy_out", "mute_reply", "mute_again"):
        return txn["patience"] >= 1
    if case == "busy_none":
        return txn["patience"] == 0
    return True


def result(end, again, steps, amount=None, grade=None, lot=None, reason=None):
    return {"end": end, "amount": amount, "grade": grade, "lot": lot, "reason": reason,
            "again": again, "steps": steps}


def plan(txn, case, mute_leave, rng):
    """Returns (turns, cut, expected result). A turn is (talker, name, symbols); cut is (turn, step) or None.
    mute_leave: the two cases, one with STOCK and one with BUSY, whose LEAVE is not acknowledged."""
    want, least, worst, patience = txn["want"], txn["least"], txn["worst"], txn["patience"]
    if case in ("busy_out", "busy_none"):
        busy = patience + 1
    elif case in ("mute_receipt", "mute_reply", "mute_again"):
        busy = rng.randint(1, patience)
    elif case == "mute_early":
        busy = 0
    else:
        busy = rng.randint(0, patience)
    turns = [("dev", "CALL", encode([txn["bay"], want]))]
    again = 0
    for _ in range(busy):
        turns.append(("mag", "REPLY", encode([BUSY])))
        if again < patience:
            again += 1
            turns.append(("dev", "DECISION", encode([AGAIN])))
        else:
            turns.append(("dev", "DECISION", encode([LEAVE])))

    def count():
        return sum(len(t[2]) for t in turns)

    def mute(where, end, acknowledged, **values):
        """The magazine stops at a random step of turn ``where``."""
        step = rng.randint(0, len(turns[where][2]) - 1)
        steps = sum(len(t[2]) for t in turns[:where]) + step
        return turns, (where, step), result(end, acknowledged, steps, **values)

    if case == "mute_again":            # the last AGAIN of the list is the one without an answer
        return mute(len(turns) - 1, "silent", again - 1)
    if case in ("busy_out", "busy_none"):
        if case in mute_leave:
            return mute(len(turns) - 1, "silent", again)
        return turns, None, result("busy", again, count())
    if case == "bare":
        reason = rng.randint(0, 3)
        turns.append(("mag", "REPLY", encode([BARE, reason])))
        return turns, None, result("bare", again, count(), reason=reason)
    if case == "shut":
        turns.append(("mag", "REPLY", encode([SHUT])))
        return turns, None, result("shut", again, count())

    grade = rng.randint(0, worst)
    if case == "taken":
        amount = rng.randint(least + 1, want - 1)
    elif case == "mute_take":
        amount, grade = least, worst
    elif case == "short":
        amount = least - 1
    elif case == "poor":
        amount, grade = rng.randint(least, 4095), rng.randint(worst + 1, 3)
    else:
        amount = rng.randint(min(want + 1, 4095), 4095)
    turns.append(("mag", "REPLY", encode([STOCK, amount, grade])))
    if case == "mute_early":
        return mute(rng.choice((0, 1)), "silent", 0)
    if case == "mute_reply":
        return mute(len(turns) - 1, "silent", again)
    if amount < least or grade > worst:
        turns.append(("dev", "DECISION", encode([LEAVE])))
        if case in mute_leave:
            return mute(len(turns) - 1, "silent", again)
        return turns, None, result("left", again, count(), amount=amount, grade=grade)
    taken = min(want, amount)
    turns.append(("dev", "DECISION", encode([TAKE, taken])))
    if case == "mute_take":
        return mute(len(turns) - 1, "silent", again)
    lot = rng.getrandbits(rng.choice((3, 8, 13, 16)))
    turns.append(("mag", "RECEIPT", encode([lot])))

    if case == "mute_receipt":
        return mute(len(turns) - 1, "lost", again, amount=taken, grade=grade)
    return turns, None, result("taken", again, count(), amount=taken, grade=grade, lot=lot)


# ---- helpers on the record of the device's drive ----
def driven(w, name, a, b):
    """All drives (0, 1, None) of the device on a lane during ticks a..b."""
    cur, seen = w.drives[name][0][1], set()
    for t, v in w.drives[name]:
        if t <= a:
            cur = v
        elif t <= b:
            seen.add(v)
    seen.add(cur)
    return seen


def is_quiet(w, a, b):
    return all(driven(w, n, a, b) == {None} for n in LANES)


def is_steady(w, a, b):
    for n in LANES:
        s = driven(w, n, a, b)
        if len(s) != 1 or None in s:
            return False
    return True


# ---- the magazine ----
def let_go(w, tick):
    yield from w.until(tick - 1)
    for n in LANES:
        w.release(n)


def request(w, k, what, t0, lo, hi, since, decision):
    """Waits for the REQ edge of a step; it must come lo..hi ticks after t0. Returns its tick."""
    got = yield from w.change(("SEAT", "REQ"), t0 + hi + G + 1 - w.t)
    if got is None:
        if decision:
            w.fail(f"exchange {k}: {what}: the deadline of {hi} ticks after {since} passed without an edge of REQ")
        w.fail(f"exchange {k}: {what}: no edge of REQ within {hi} ticks after {since}")
    if w.level("SEAT") == 0:
        w.fail(f"exchange {k}: {what}: SEAT fell although this step was still to come")
    if w.t < t0 + lo - G:
        w.fail(f"exchange {k}: {what}: REQ moved {w.t - t0} ticks after {since}, at least {lo} are required")
    return w.t


def calm(w, k, what, tr):
    """Between a REQ edge and its ACK edge neither REQ nor SEAT may move."""
    if w.edges("REQ", tr + 1, w.t + 1):
        w.fail(f"exchange {k}: {what}: REQ moved again before ACK had answered")
    if w.edges("SEAT", tr + 1, w.t + 1):
        w.fail(f"exchange {k}: {what}: SEAT fell while the head had to wait for ACK")


def magazine(w, txns):
    cases = list(CASES)
    w.rng.shuffle(cases)
    while not all(fits(c, t) for c, t in zip(cases, txns)):
        w.rng.shuffle(cases)
    mute_leave = (w.rng.choice(("short", "poor")), w.rng.choice(("busy_out", "busy_none")))
    w.log["expected"], w.log["finished"] = [], 0
    fall = None
    for k, txn in enumerate(txns):
        turns, cut, expected = plan(txn, cases[k], mute_leave, w.rng)
        yield from w.begun(k)
        if w.level("SEAT") and w.trace["SEAT"][-1][0] < w.t - G:
            w.fail(f"exchange {k}: SEAT rose before the exchange was asked for")
        if (yield from w.wait("SEAT", 1, GIVE_UP)) is None:
            w.fail(f"exchange {k}: SEAT did not rise within {GIVE_UP} ticks after transact was called")
        rise = w.trace["SEAT"][-1][0]
        if fall is not None and rise - fall < 400 - G:
            w.fail(f"exchange {k}: SEAT was low for only {rise - fall} ticks, at least 400 are required")

        ack = 0
        ref = rise              # the edge from which the next time is measured
        quiet = None            # from this tick on the device must not drive the lanes
        mine = False            # the magazine drives the lanes
        muted = None
        for ti, (talker, name, symbols) in enumerate(turns):
            for i, (g, m) in enumerate(symbols):
                what = f"{name} step {i + 1}"
                if ti == 0 and i == 0:
                    lo, hi, since = 40, 400, "the rise of SEAT"
                elif i:
                    lo, hi, since = 30, 600, "the ACK edge before"
                elif talker == "dev":
                    lo, hi, since = 100, 144, "the last ACK edge of the REPLY"
                else:
                    lo, hi, since = 90, 600, "the last ACK edge of the head's message"
                tr = yield from request(w, k, what, ref, lo, hi, since, talker == "dev" and ti > 0 and i == 0)

                if talker == "dev":
                    if quiet is not None:
                        if not is_quiet(w, quiet, ref + 70 - G):
                            w.fail(f"exchange {k}: {what}: the head drove a lane earlier than 70 ticks after {since}")
                        quiet = None
                    if not is_steady(w, tr - 16 + G, tr):
                        w.fail(f"exchange {k}: {what}: the lanes were not driven and steady for 16 ticks before the REQ edge")
                    got = (w.level("L0") + 2 * w.level("L1"), w.level("M"))
                    if got != (g, m):
                        w.fail(f"exchange {k}: {what}: the lanes carry g={got[0]} M={got[1]}, "
                               f"the rules give g={g} M={m}")
                    if cut == (ti, i):
                        muted = tr
                        break
                    yield from w.until(tr + w.span(20, 60, 300) - 1)
                    calm(w, k, what, tr)
                    if not is_steady(w, tr - 16 + G, w.t):
                        w.fail(f"exchange {k}: {what}: the lanes were not held until the ACK edge")
                else:
                    if i == 0 and not is_quiet(w, quiet, w.t):
                        w.fail(f"exchange {k}: the head had not let go of the lanes 60 ticks after the last ACK edge of its message")
                    if cut == (ti, i):
                        muted = tr
                        break
                    put = tr + w.span(10, 20, 30)
                    yield from w.until(put - 1)
                    calm(w, k, what, tr)
                    w.drive("L0", g & 1)
                    w.drive("L1", g >> 1)
                    w.drive("M", m)
                    mine = True
                    yield from w.until(put + w.span(20, 40, 250) - 1)
                    calm(w, k, what, tr)
                ack ^= 1
                w.drive("ACK", ack)
                ref = w.t + 1
            if muted is not None:
                break
            if talker == "dev":
                quiet = ref + 60 + G
            else:
                w.add_peer(let_go(w, ref + w.span(40, 50, 60)))
                mine = False

        # ---- the end of the exchange ----
        if muted is not None:
            t0, lo, hi, since = muted, 900, 1100, "the REQ edge that was not acknowledged"
        else:
            t0, lo, hi, since = ref, 90, 200, "the last ACK edge"
        got = yield from w.change(("SEAT", "REQ"), t0 + hi + G + 1 - w.t)
        if got is None:
            w.fail(f"exchange {k}: SEAT did not fall within {hi} ticks after {since}")
        if w.level("SEAT"):
            if muted is not None:
                w.fail(f"exchange {k}: REQ moved although ACK had not answered the step before")
            if talker == "mag":
                w.fail(f"exchange {k}: REQ moved after a {name} that must not be answered")
            w.fail(f"exchange {k}: REQ moved after the last step of the exchange")
        fall = w.t
        if not lo - G <= fall - t0:
            w.fail(f"exchange {k}: SEAT fell {fall - t0} ticks after {since}, allowed are {lo} to {hi}")
        if muted is not None and talker == "dev":
            if not is_steady(w, muted - 16 + G, muted + 880 - G):
                w.fail(f"exchange {k}: the unacknowledged symbol was not held for 880 ticks after its REQ edge")
        req_high = w.level_at("REQ", fall - 1)
        if mine:
            w.add_peer(let_go(w, fall + w.span(10, 50, 100)))
        if ack:
            yield from w.until(fall + w.span(20, 100, 200) - 1)
            w.drive("ACK", 0)
        yield from w.until(fall + 210)
        back = w.edges("REQ", fall, w.t + 1)
        if req_high:
            if len(back) != 1 or not 20 - G <= back[0][0] - fall <= 100 + G:
                w.fail(f"exchange {k}: REQ did not return to 0 once, 20 to 100 ticks after the fall of SEAT")
        elif back:
            w.fail(f"exchange {k}: REQ moved after the fall of SEAT although it was low already")
        if quiet is not None and not is_quiet(w, quiet, w.t):
            w.fail(f"exchange {k}: the head drove a lane when it was not its turn")
        w.log["expected"].append(expected)
        w.log["finished"] = k + 1


def peers(w, txns):
    return [magazine(w, txns)]


# ---- after the run ----
def check(w, txns, replies):
    n = len(txns)
    if w.log.get("finished", 0) < n:
        w.fail(f"exchange {w.log.get('finished', 0)} never took place completely on the wires")
    if w.trace["SEAT"][0][1] or w.trace["REQ"][0][1]:
        w.fail("SEAT and REQ must be low when the setup is over")
    seat = w.edges("SEAT")
    if len(seat) != 2 * n:
        w.fail(f"SEAT has {len(seat)} edges in {n} exchanges, there must be {2 * n}")

    # pauses, while SEAT is low
    start = w.trace["SEAT"][0][0]
    pauses = [(start, start, seat[0][0])]
    for j in range(n):
        f = seat[2 * j + 1][0]
        end = seat[2 * j + 2][0] if j + 1 < n else w.t
        pauses.append((f + 100 + G, f + 60 + G, end))
    for j, (a_req, a_lane, end) in enumerate(pauses):
        where = f"in the pause before exchange {j}" if j < n else "after the last exchange"
        if w.edges("REQ", a_req + 1, end + 1):
            w.fail(f"{where}: REQ moved while SEAT was low")
        if not is_quiet(w, a_lane, end - G - 1):
            w.fail(f"{where}: the head drove a lane while SEAT was low")

    if len(replies) != n:
        w.fail(f"{len(replies)} results for {n} exchanges")
    for k, (want, got) in enumerate(zip(w.log["expected"], replies)):
        if not isinstance(got, dict):
            w.fail(f"exchange {k}: transact returned {got!r}, not a dict")
        if set(got) != set(want):
            w.fail(f"exchange {k}: transact returned the keys {sorted(map(str, got))}, required are {sorted(want)}")
        for key, v in want.items():
            if type(got[key]) is not type(v) or got[key] != v:
                w.fail(f"exchange {k}: transact returned {key}={got[key]!r}, correct is {v!r}")
