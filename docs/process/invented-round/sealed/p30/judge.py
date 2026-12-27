"""Test of the DRAWBRIDGE protocol: plays the cartridge (peer) and judges the dispenser (device)."""
from wires import Fail

WIRES = {"ASK": "out", "BEAT": "in", "LINE": "bidir1"}
IDLE = {"BEAT": 0}
READY = None
MAX_TICKS = 1_200_000
TAIL = 4000

GRACE = 2
PATIENCE = 120_000

REQUEST = {"draw": 0xD, "peek": 0x3}
OFFER, LEVEL, REFUSE = 0x6, 0x9, 0xC
TAKE, LEAVE, AGAIN, DROP = 0xA, 0x5, 0xE, 0x1

# What the peer does after the request, step by step. Every run contains every case.
#   tag                  a stray answer: the kind fits, but the tag is wrong
#   refusal              a stray answer: a REFUSE with a wrong tag
#   kind, unknown        a stray answer: the tag is right, but the kind is that of the other request or does not exist
#   hurt                 a damaged answer
#   good                 the true answer, which ends the exchange
#   none                 silence instead of an answer
#   cut                  silence in the middle of an answer
#   half                 the true answer, then silence in the middle of the verdict
DRAW_CASES = {
    "take": ("refusal", "good"),        # least = value = amount
    "under": ("hurt", "tag", "good"),   # value = least - 1
    "over": ("kind", "good"),           # value = amount + 1
    "refuse": ("unknown", "good"),
    "drop": ("hurt", "hurt"),
    "half_verdict": ("half",),          # least < value < amount
    "half_request": (),                 # silence in the middle of the request
    "lost_claim": (),                   # silence after a claim, of the request or of an AGAIN
}
PEEK_CASES = {
    "level": ("kind", "hurt", "good"),
    "peek_refuse": ("tag", "unknown", "good"),
    "mute": ("hurt", "none"),
    "cut": ("refusal", "cut"),
}
STRAYS = ("tag", "refusal", "kind", "unknown")

REQUEST_ROWS = ("kind", "slot", "tag", "amount high", "amount middle", "amount low")
VERDICT_ROWS = ("code", "tag", "echo")


# ---- coding ----
def nibble(v):
    return [v >> 3 & 1, v >> 2 & 1, v >> 1 & 1, v & 1]


def nibbles3(v):
    return [v >> 8 & 15, v >> 4 & 15, v & 15]


def encode(rows, seed):
    """All bits of a message in the order sent. seed: 0 from the device, 1 from the peer."""
    grid = [nibble(r) for r in rows]
    grid.append([sum(b[(i + j) % 4] for i, b in enumerate(grid)) & 1 for j in range(4)])
    out, stair = [], seed
    for b in grid:
        stair ^= sum(b) & 1
        out += b + [stair]
    return out


def damage(bits, how, rng):
    """A damaged copy of a 35 bit answer. Every kind of damage breaks the check rule."""
    if how == "row":                                    # two bits of one row: only the diagonals show it
        i = rng.randrange(6)
        hit = [5 * i + c for c in rng.sample(range(4), 2)]
    elif how == "diagonal":                             # two bits of one diagonal: only the stairs show it
        j = rng.randrange(4)
        hit = [5 * i + (i + j) % 4 for i in rng.sample(range(6), 2)]
    elif how == "stair":                                # one stair bit
        hit = [5 * rng.randrange(7) + 4]
    else:                                               # a diagonal bit and the last stair bit
        hit = [30 + rng.randrange(4), 34]
    return [b ^ (n in hit) for n, b in enumerate(bits)]


# ---- what the user asks for ----
def transactions(rng):
    kinds = ["draw"] * len(DRAW_CASES) + ["peek"] * len(PEEK_CASES)
    rng.shuffle(kinds)
    exact = rng.choice([k for k, kind in enumerate(kinds) if kind == "draw"])
    txns = []
    for k, kind in enumerate(kinds):
        amount = least = 0
        if kind == "draw":
            amount = rng.randint(40, 4000)
            least = amount if k == exact else rng.randint(amount // 4, amount - 10)
        txns.append({"kind": kind, "slot": rng.randrange(16), "tag": rng.randrange(16),
                     "amount": amount, "least": least})
    return txns


# ---- the peer ----
def clock(w, first, count, bits=None):
    """Sends ``count`` beats, the first rising at tick ``first``; puts ``bits`` on LINE. Returns rises and falls."""
    rises, falls = [], []
    at = first
    for n in range(count):
        yield from w.until(at - 1)
        w.drive("BEAT", 1)
        rise = w.t + 1
        rises.append(rise)
        if bits is not None:
            yield from w.until(rise - 1 + w.span(0, 10, 20))
            w.drive("LINE", bits[n])
        yield from w.until(rise - 1 + w.span(50, 60, 80))
        w.drive("BEAT", 0)
        falls.append(w.t + 1)
        at = falls[-1] + w.span(50, 60, 80)
    return rises, falls


def listen(w, k, ex, name, claim, want, row_names, count=None):
    """Clocks a message out of the device, or only its first ``count`` beats, and judges it.
    Returns the tick of the last BEAT fall."""
    whole = count is None
    rises, falls = yield from clock(w, claim + w.span(120, 200, 400), len(want) if whole else count)
    yield from w.until(falls[-1] + (60 + GRACE + 2 if whole else 2))
    verify(w, k, ex, name, claim, rises, falls, want, row_names, whole)
    return falls[-1]


def verify(w, k, ex, name, claim, rises, falls, want, row_names, whole):
    """Judges a message of the device, after the time for letting LINE go if it is whole."""
    last = falls[-1]
    if w.edges("ASK", ex["up"] + 1):
        w.fail("exchange %d: ASK fell during or right after the %s" % (k, name))
    release = None
    for t, d in w.drives["LINE"]:
        if t <= claim:
            continue
        if t > last:
            if not whole:
                break
            if d is not None:
                w.fail("exchange %d: LINE changed after the last beat of the %s, before the device let it go" % (k, name))
            release = t
            break
        if d is None:
            w.fail("exchange %d: the device stopped driving LINE in the middle of the %s" % (k, name))
        if not any(r - GRACE <= t <= r + 36 + GRACE for r in rises):
            w.fail("exchange %d: LINE changed outside the 36 ticks after a BEAT rise in the %s" % (k, name))
    if whole:
        if release is None or not last + 10 - GRACE <= release <= last + 60 + GRACE:
            w.fail("exchange %d: LINE was not let go 10 to 60 ticks after the last BEAT fall of the %s" % (k, name))
        ex["turns"].append((claim, release))
    got = [w.level_at("LINE", f) for f in falls]
    rows = len(want) // 5
    text = lambda b: "".join(map(str, b))
    for i in range(rows):
        g = got[5 * i:5 * i + 5]
        x = want[5 * i:5 * i + 5][:len(g)]
        if g[:4] != x[:4]:
            if i == rows - 1:
                w.fail("exchange %d: the diagonal bits of the %s are %s instead of %s" % (k, name, text(g[:4]), text(x[:4])))
            w.fail("exchange %d: row %d (%s) of the %s is %s instead of %s"
                   % (k, i, row_names[i], name, text(g[:4]), text(x[:4])))
        if g[4:] != x[4:]:
            w.fail("exchange %d: the stair bit of row %d of the %s is wrong" % (k, i, name))


def reaction(w, k, ex, last, lo, hi, what, verdict):
    """Waits for the claim (verdict=True) or the fall of ASK (verdict=False). Returns its tick."""
    yield from w.until(last + lo - GRACE - 1)
    if w.edges("ASK", ex["up"] + 1) or w.dev["LINE"] is not None:
        w.fail("exchange %d: the device reacted too early, less than %d ticks after %s" % (k, lo, what))
    while True:
        left = last + hi + GRACE + 1 - w.t
        if left <= 0 or (yield from w.change(("ASK", "LINE"), left)) is None:
            w.fail("exchange %d: no reaction within %d ticks after %s" % (k, hi, what))
        if w.level("ASK") == 0 or w.dev["LINE"] is not None:
            break
    if verdict:
        if w.level("ASK") == 0:
            w.fail("exchange %d: ASK fell after %s, which needs a verdict" % (k, what))
        if w.level("LINE"):
            w.fail("exchange %d: the device claimed LINE after %s without driving it low" % (k, what))
    else:
        if w.dev["LINE"] is not None:
            w.fail("exchange %d: the device drove LINE after %s, which must not be answered" % (k, what))
        ex["down"] = w.t
    return w.t


def silence(w, k, ex, last):
    """The peer is silent while the device waits for an answer or for the rest of it."""
    yield from reaction(w, k, ex, last, 2800, 3400, "the last BEAT edge before the silence", False)


def held_silence(w, k, ex, claim, last):
    """The peer is silent while the device drives LINE. ``last``: tick of the claim or of the last BEAT fall."""
    yield from w.until(last + 2800 - GRACE - 1)
    if w.edges("ASK", ex["up"] + 1):
        w.fail("exchange %d: ASK fell too early, less than 2800 ticks after the silence began" % k)
    down = yield from w.wait("ASK", 0, last + 3400 + GRACE + 1 - w.t)
    if down is None:
        w.fail("exchange %d: ASK did not fall within 3400 ticks of silence while the device was sending" % k)
    yield from w.until(down + GRACE)
    moves = [(t, d) for t, d in w.drives["LINE"] if t > last]
    if moves and moves[0][1] is not None:
        w.fail("exchange %d: LINE changed during the silence, without a BEAT rise" % k)
    if not moves or not down - 60 - GRACE <= moves[0][0]:
        w.fail("exchange %d: LINE was not let go together with the fall of ASK or up to 60 ticks earlier" % k)
    ex["turns"].append((claim, moves[0][0]))
    ex["down"] = down


def exchange(w, k, txn, case, wounds):
    ex = w.log["ex"][k]
    rng = w.rng
    draw, tag = txn["kind"] == "draw", txn["tag"]
    amount, least = txn["amount"], txn["least"]
    steps = (DRAW_CASES if draw else PEEK_CASES)[case]
    reply = ex["reply"] = {"status": "silent", "value": None, "note": None, "damaged": 0, "strays": 0}

    # the request
    if (yield from w.wait("ASK", 1, PATIENCE)) is None:
        w.fail("exchange %d: ASK did not rise within %d ticks" % (k, PATIENCE))
    ex["up"] = up = w.edges("ASK")[-1][0]
    claim = yield from w.wait("LINE", 0, max(1, up + 60 + GRACE + 1 - w.t))
    if claim is None or not up + 20 - GRACE <= claim <= up + 60 + GRACE:
        w.fail("exchange %d: LINE was not driven low 20 to 60 ticks after ASK rose" % k)
    rows = [REQUEST[txn["kind"]], txn["slot"], tag] + (nibbles3(amount) if draw else [])
    want = encode(rows, 0)
    if case == "lost_claim":
        if rng.random() < 0.5:
            yield from held_silence(w, k, ex, claim, claim)
            return
        steps = ("hurt",)
    if case == "half_request":
        last = yield from listen(w, k, ex, "request", claim, want, REQUEST_ROWS, rng.randint(1, len(want) - 1))
        yield from held_silence(w, k, ex, claim, last)
        return
    last = yield from listen(w, k, ex, "request", claim, want, REQUEST_ROWS)

    # the true answer
    kind, value, note = (OFFER if draw else LEVEL), rng.randrange(4096), rng.randrange(16)
    if case == "take":
        value = amount
    elif case == "under":
        value = least - 1
    elif case == "over":
        value = amount + 1
    elif case in ("refuse", "peek_refuse"):
        kind = REFUSE
    elif case == "half_verdict":
        value = rng.randint(least + 1, amount - 1)
    elif draw:
        value = rng.randint(least, amount)
    good = encode([kind, tag] + nibbles3(value) + [note], 1)
    first = last + w.span(200, 600, 2000)

    for step in steps:
        if step == "none":
            yield from silence(w, k, ex, last)
            return
        bits = good
        if step in STRAYS:
            skind, stag = (OFFER if draw else LEVEL), tag
            if step in ("tag", "refusal"):
                stag ^= rng.randint(1, 15)
                if step == "refusal":
                    skind = REFUSE
            elif step == "kind":
                skind = LEVEL if draw else OFFER
            else:
                skind = rng.choice([n for n in range(16) if n not in (OFFER, LEVEL, REFUSE)])
            svalue = rng.randint(least, amount) if draw else rng.randrange(4096)
            bits = encode([skind, stag] + nibbles3(svalue) + [rng.randrange(16)], 1)
        elif step == "hurt":
            bits = damage(good, wounds.pop(), rng)
        elif step == "cut":
            bits = good[:rng.randint(5, 30)]
        _, falls = yield from clock(w, first, len(bits), bits)
        last = falls[-1]
        yield from w.until(last - 1 + w.span(10, 30, 60))
        w.release("LINE")

        if step == "cut":
            yield from silence(w, k, ex, last)
            return
        if step in STRAYS:
            reply["strays"] += 1
            first = last + w.span(600, 1000, 2000)
            yield from w.until(first - 2)
            if w.edges("ASK", ex["up"] + 1) or any(t > last for t, _ in w.drives["LINE"]):
                w.fail("exchange %d: the device reacted to a stray answer, which must not be answered" % k)
            continue
        if step == "hurt":
            reply["damaged"] += 1
            bad = reply["damaged"]
            what, code, echo = "the damaged answer", AGAIN if bad == 1 else DROP, bad
        elif kind != OFFER:
            yield from reaction(w, k, ex, last, 120, 480, "the refusal" if kind == REFUSE else "the level", False)
            reply.update(status="refused" if kind == REFUSE else "level", value=value, note=note)
            return
        else:
            a, b, c = nibbles3(value)
            what, code, echo = "the offer", TAKE if least <= value <= amount else LEAVE, a ^ b ^ c

        # the verdict
        claim = yield from reaction(w, k, ex, last, 120, 480, what, True)
        if case == "lost_claim":
            yield from held_silence(w, k, ex, claim, claim)
            return
        want = encode([code, tag, echo], 0)
        if step == "half":
            last = yield from listen(w, k, ex, "verdict on " + what, claim, want, VERDICT_ROWS, rng.randint(5, 19))
            yield from held_silence(w, k, ex, claim, last)
            return
        last = yield from listen(w, k, ex, "verdict on " + what, claim, want, VERDICT_ROWS)
        if code == AGAIN:
            first = last + w.span(200, 600, 2000)
            continue
        down = yield from w.wait("ASK", 0, last + 480 + GRACE + 1 - w.t)
        if down is None or down < last + 100 - GRACE:
            w.fail("exchange %d: ASK did not fall 100 to 480 ticks after the last BEAT fall of the verdict" % k)
        ex["down"] = down
        if code == DROP:
            reply["status"] = "damaged"
        else:
            reply.update(status="taken" if code == TAKE else "left", value=value, note=note)
        return


def cartridge(w, txns):
    if w.trace["ASK"][0][1] != 0:
        w.fail("before exchange 0: ASK was not low at the end of the setup")
    if w.drives["LINE"][0][1] is not None:
        w.fail("before exchange 0: the device drove LINE at the end of its setup")
    draws = [c for c in DRAW_CASES if c != "take"]
    peeks = list(PEEK_CASES)
    wounds = ["row", "diagonal", "stair", "closing"]    # all four occur in the cases "under", "drop" and "level"
    for pile in (draws, peeks, wounds):
        w.rng.shuffle(pile)
    for k, txn in enumerate(txns):
        if txn["kind"] == "peek":
            case = peeks.pop()
        else:
            case = "take" if txn["least"] == txn["amount"] else draws.pop()
        if case in ("under", "drop", "level"):
            mine = [wounds.pop() for _ in range(2 if case == "drop" else 1)]
        else:
            mine = [w.rng.choice(("row", "diagonal", "stair", "closing"))]
        yield from w.begun(k)
        yield from exchange(w, k, txn, case, mine)


def peers(w, txns):
    w.log["ex"] = [{"up": None, "down": None, "turns": [], "reply": None} for _ in txns]
    return [cartridge(w, txns)]


# ---- after the run ----
def same(a, b):
    return type(a) is type(b) and a == b


def check(w, txns, replies):
    log = w.log["ex"]
    for k, ex in enumerate(log):
        if ex["up"] is None:
            raise Fail("exchange %d: never started, ASK did not rise" % k)
        if ex["down"] is None:
            raise Fail("exchange %d: not finished on the wires at the end of the run" % k)

    edges = [t for t, _ in w.edges("ASK")]
    wanted = [t for ex in log for t in (ex["up"], ex["down"])]
    for t in edges:
        if t not in wanted:
            raise Fail("%s: extra edge on ASK" % where(log, t))
    turns = [s for ex in log for s in ex["turns"]]
    for t, _ in w.drives["LINE"][1:]:
        if not any(a <= t <= b for a, b in turns):
            raise Fail("%s: the device drove LINE when it was not its turn" % where(log, t))

    if len(replies) != len(txns):
        raise Fail("%d results were returned for %d exchanges" % (len(replies), len(txns)))
    keys = ("status", "value", "note", "damaged", "strays")
    for k, (ex, got) in enumerate(zip(log, replies)):
        want = ex["reply"]
        if not isinstance(got, dict) or set(got) != set(keys):
            raise Fail("exchange %d: transact did not return a dict with exactly the keys %s" % (k, ", ".join(keys)))
        for key in keys:
            if not same(got[key], want[key]):
                raise Fail("exchange %d: returned %s is %r instead of %r" % (k, key, got[key], want[key]))


def where(log, t):
    """Names the exchange that a tick belongs to."""
    k = None
    for n, ex in enumerate(log):
        if ex["up"] <= t:
            k = n
    if k is None:
        return "before exchange 0"
    return ("exchange %d" if t <= log[k]["down"] else "after exchange %d") % k
