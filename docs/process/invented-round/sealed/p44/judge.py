"""Test of a QUINTRA bay. The peer is the battery pack. The rules are those of sheet.md."""
from wires import Fail  # noqa: F401  (part of the interface)

U = ["U0", "U1", "U2", "U3", "U4"]
D = ["D0", "D1", "D2", "D3", "D4"]

WIRES = {**{n: "out" for n in U}, **{n: "in" for n in D}, "TIE": "od"}
IDLE = {n: 0 for n in D}
READY = None
MAX_TICKS = 1_200_000
TAIL = 4000

GRACE = 2
GIVE_UP = 200_000
LEAD = (60, 90, 120)
SYMBOL = (64, 80, 96)
SKEW = (0, 2, 6)
END = (60, 90, 120)
RELAX = (20, 50, 80)
FLINCH = (160, 200, 240)
REACT = (120, 330, 540)
ANSWER = (200, 600, 1500)
PAUSE, PATIENCE = 400, 2400

CODE = [7, 11, 13, 14, 15, 19, 21, 22, 23, 25, 26, 27, 28, 29, 30, 31]
BAY, PACK = 0x5A, 0xA5
KEYS = ("status", "asks", "bad", "charge", "volts", "limit", "temp", "grant", "why", "reason", "wait")

# (flinches of the pack, damaged answers, what the pack finally says)
CASES = [
    (0, 0, "low"), (0, 0, "pass"), (0, 0, "refuse"), (0, 0, "stray offer"), (0, 1, "stray refuse"),
    (0, 0, "silent"), (0, 1, "silent"), (1, 0, "silent"),
    (1, 0, "full"), (1, 1, "passes"), (0, 2, "low"), (2, 0, "full"),
]
DAMAGES = ["check", "thin", "short", "long", "kind"]    # as many as there are damaged answers in CASES


# ---- coding ----
def check_nibbles(start, body):
    p, q = start, 0x3C
    for n in body:
        x = p ^ q
        p = ((x << 3 | x >> 5) + n) & 255
        q = (5 * q + p) & 255
    return [p & 15, p >> 4, q & 15, q >> 4]


def pack_fields(fields):
    return [value >> 4 * i & 15 for _, count, value in fields for i in range(count)]


def transactions(rng):
    out = []
    for ticket in rng.sample(range(65536), len(CASES)):
        want = rng.randint(120, 4000)
        out.append({"bay": rng.randint(0, 255), "ticket": ticket, "want": want,
                    "need": rng.randint(20, want - 20), "vmax": rng.randint(5000, 60000)})
    return out


# ---- listening to the device ----
def tie_fell(w):
    return w.edges("TIE")[-1][0]


def opening(w, k):
    """Wait for the first fall of TIE in exchange k."""
    while w.txn < k:
        if w.level("TIE") == 0:
            if k == 0:
                w.fail("the device pulled TIE low before the first exchange was asked for")
            w.fail("exchange %d: the device pulled TIE low although this exchange was already over" % (k - 1))
        yield from w.change(("*", "TIE"))
    if (yield from w.wait("TIE", 0, GIVE_UP)) is None or w.txn > k:
        w.fail("exchange %d: the device never started it" % k)
    if k:
        gap, least = tie_fell(w) - w.log["over"][k - 1], w.log["pause"][k - 1]
        if gap < least - GRACE:
            w.fail("exchange %d: it began %d ticks after the last rise of TIE, the pause must be at least %d"
                   % (k, gap, least))


def within(w, k, value, limits, text):
    if not limits[0] - GRACE <= value <= limits[2] + GRACE:
        w.fail("exchange %d: %s took %d ticks, allowed are %d to %d" % (k, text, value, limits[0], limits[2]))


def hear(w, k, what):
    """TIE is low, pulled by the device. Returns (tick of the rise of TIE, nibbles)."""
    fall = tie_fell(w)
    rise = yield from w.wait("TIE", 1, 6000)
    if rise is None:
        w.fail("exchange %d: the device held TIE low for more than 6000 ticks in its %s" % (k, what))
    w.log["sent"].append((fall, rise, k, what))
    for n in U:
        if w.level_at(n, fall - 1):
            w.fail("exchange %d: lane %s was not at rest (0) when TIE fell for the %s" % (k, n, what))
    edges = sorted((t, i) for i, n in enumerate(U) for t, _ in w.edges(n, fall, rise + 1))
    if what == "flinch":
        if edges:
            w.fail("exchange %d: a flinch was due after the damaged message, but the device changed its lanes" % k)
        within(w, k, rise - fall, FLINCH, "the flinch (TIE low)")
        return rise, []
    if not edges:
        w.fail("exchange %d: the device pulled TIE low without any symbol where its %s was due" % (k, what))
    groups = []                                         # [first tick, lanes]
    for t, i in edges:
        if groups and t - groups[-1][0] <= SKEW[2] + GRACE:
            if i in groups[-1][1]:
                w.fail("exchange %d: lane U%d changed twice within symbol %d of the %s" % (k, i, len(groups) - 1, what))
            groups[-1][1].append(i)
        else:
            groups.append([t, [i]])
    within(w, k, groups[0][0] - fall, LEAD, "the lead from the fall of TIE to the first symbol of the %s" % what)
    for j in range(1, len(groups)):
        within(w, k, groups[j][0] - groups[j - 1][0], SYMBOL,
               "the symbol time from symbol %d to the next change of lanes (skew is at most 6) in the %s" % (j - 1, what))
    nibbles = []
    for j, (_, lanes) in enumerate(groups):
        if len(lanes) < 3:
            w.fail("exchange %d: symbol %d of the %s toggles only %d lanes, at least three must toggle"
                   % (k, j, what, len(lanes)))
        nibbles.append(CODE.index(sum(1 << i for i in lanes)))
    within(w, k, rise - groups[-1][0], END, "the tail from the last symbol of the %s to the rise of TIE" % what)
    return rise, nibbles


def expect(w, k, what, fields, nibbles):
    """Compare a message of the device with what it must be."""
    body = pack_fields(fields)
    if nibbles[0] != fields[0][2]:
        w.fail("exchange %d: field kind is %d where a %s with kind %d was due" % (k, nibbles[0], what, fields[0][2]))
    if len(nibbles) != len(body) + 4:
        w.fail("exchange %d: the %s has %d symbols, it must have %d" % (k, what, len(nibbles), len(body) + 4))
    at = 0
    for name, count, value in fields:
        got = sum(n << 4 * i for i, n in enumerate(nibbles[at:at + count]))
        at += count
        if got != value:
            w.fail("exchange %d: %s field %s is 0x%X, it must be 0x%X%s"
                   % (k, what, name, got, value, " (low nibble first)" if count > 1 else ""))
    good = check_nibbles(BAY, body)
    if nibbles[at:] != good:
        w.fail("exchange %d: the check field of the %s is %s, it must be %s (nibbles as sent)" % (k, what, nibbles[at:], good))


def reaction(w, k, rise, to):
    """Wait for the device to pull TIE low after the pack let it go at ``rise``."""
    t = yield from w.wait("TIE", 0, REACT[2] + 2000)
    if t is None or w.txn > k:
        w.fail("exchange %d: the device did not react to %s" % (k, to))
    gap = tie_fell(w) - rise
    if gap > REACT[2] + GRACE:
        w.fail("exchange %d: the device reacted to %s after %d ticks, later than the allowed %d" % (k, to, gap, REACT[2]))
    if gap < REACT[0] - GRACE:
        w.fail("exchange %d: the device reacted to %s after %d ticks, sooner than the allowed %d" % (k, to, gap, REACT[0]))


# ---- talking to the device ----
def before_answer(w, k):
    if (yield from w.edge("TIE", "fall", w.span(*ANSWER) - 1)) is not None:
        w.fail("exchange %d: the device pulled TIE low while the pack's answer was due" % k)


def let_go(w, k):
    w.release("TIE")
    yield from w.sleep(1)
    if w.level("TIE") == 0:
        w.fail("exchange %d: the device pulled TIE low while the pack was pulling it" % k)
    return w.t


def pack_flinch(w, k):
    yield from before_answer(w, k)
    w.drive("TIE", 0)
    yield from w.sleep(w.span(*FLINCH))
    return (yield from let_go(w, k))


def talk(w, k, masks):
    yield from before_answer(w, k)
    w.drive("TIE", 0)
    state, at = 0, w.t + w.span(*LEAD)
    for j, mask in enumerate(masks):
        if j:
            at += w.span(*SYMBOL)
        lanes = [i for i in range(5) if mask >> i & 1]
        first = w.rng.choice(lanes)
        for late, i in sorted((0 if i == first else w.span(*SKEW), i) for i in lanes):
            yield from w.until(at + late)
            state ^= 1 << i
            w.drive(D[i], state >> i & 1)
    yield from w.until(at + w.span(*END))
    rise = yield from let_go(w, k)
    yield from w.until(rise + w.span(*RELAX) - 1)
    for n in D:
        w.drive(n, 0)
    return rise


def damaged(rng, body, how):
    """Lane masks of a message that breaks one rule of section 6."""
    nibbles = body + check_nibbles(PACK, body)
    if how == "check":                                  # one wrong nibble is always found by the check
        i = rng.randrange(1, len(nibbles))
        nibbles[i] = (nibbles[i] + rng.randint(1, 15)) & 15
    elif how == "kind":
        other = [rng.choice([n for n in range(16) if n not in (6, 9)])] + body[1:]
        nibbles = other + check_nibbles(PACK, other)
    elif how == "short":
        nibbles = nibbles[:-rng.randint(1, 3)]
    elif how == "long":
        nibbles = nibbles + [rng.randrange(16) for _ in range(rng.randint(1, 3))]
    masks = [CODE[n] for n in nibbles]
    if how == "thin":
        masks[rng.randrange(1, len(masks))] = rng.choice([m for m in range(1, 32) if m not in CODE])
    return masks


def answer(rng, txn, final):
    """Fields of the pack's answer, as a dict of values with its kind."""
    want, need, vmax = txn["want"], txn["need"], txn["vmax"]
    if final in ("refuse", "stray refuse"):
        ticket = txn["ticket"] ^ (1 << rng.randrange(16) if final == "stray refuse" else 0)
        return {"kind": 9, "reason": rng.randrange(16), "ticket": ticket, "wait": rng.randrange(4096)}
    a = {"kind": 6, "charge": rng.randint(0, 100), "ticket": txn["ticket"], "volts": rng.randint(3000, vmax),
         "limit": rng.randint(want, 4095), "temp": rng.randint(1, 44), "seal": rng.randrange(65536)}
    if final == "low":                                  # just good enough
        a.update(volts=vmax, limit=rng.choice([need, rng.randint(need, want - 1)]), temp=rng.choice([0, 45]))
    elif final == "pass":                               # just not good enough, in one point
        a.update(rng.choice([{"volts": vmax + 1}, {"limit": need - 1}, {"temp": 46}]))
    elif final == "passes":                             # bad in every point
        a.update(volts=rng.randint(vmax + 1, 65535), limit=rng.randint(0, need - 1), temp=rng.randint(-40, -1))
    elif final == "stray offer":
        a["ticket"] ^= 1 << rng.randrange(16)
    return a


def answer_body(a):
    if a["kind"] == 9:
        sizes = (("kind", 1), ("reason", 1), ("ticket", 4), ("wait", 3))
    else:
        sizes = (("kind", 1), ("charge", 2), ("ticket", 4), ("volts", 4), ("limit", 3), ("temp", 2), ("seal", 4))
    return pack_fields([(n, c, a[n] & (1 << 4 * c) - 1) for n, c in sizes])


# ---- the pack ----
def one_exchange(w, k, txn, case, damages):
    """Returns (tick of the last rise of TIE, least pause after it, what transact must return)."""
    flinches, bads, final = case
    reply = dict.fromkeys(KEYS)
    reply.update(asks=1, bad=0)

    def ask(attempt):
        rise, nibbles = yield from hear(w, k, "ASK")
        expect(w, k, "ASK", [("kind", 1, 1), ("try", 1, attempt), ("bay", 2, txn["bay"]),
                             ("ticket", 4, txn["ticket"]), ("want", 3, txn["want"])], nibbles)
        return rise

    rise = yield from ask(0)
    for i in range(flinches):
        rise = yield from pack_flinch(w, k)
        if i == 1:
            reply["status"] = "unheard"
            return rise, PAUSE, reply
        yield from reaction(w, k, rise, "the pack's flinch")
        rise = yield from ask(1)
        reply["asks"] = 2

    a = answer(w.rng, txn, final)
    body = answer_body(a)
    for i in range(bads):
        rise = yield from talk(w, k, damaged(w.rng, body, damages.pop()))
        reply["bad"] = i + 1
        if i == 1:
            reply["status"] = "damaged"
            return rise, PAUSE, reply
        yield from reaction(w, k, rise, "a damaged message")
        rise, _ = yield from hear(w, k, "flinch")

    if final == "silent":                               # nothing follows the last ASK or flinch of the device
        reply["status"] = "silent"
        return rise, PATIENCE, reply
    rise = yield from talk(w, k, [CODE[n] for n in body + check_nibbles(PACK, body)])
    if final in ("stray offer", "stray refuse"):
        reply["status"] = "stray"
        return rise, PAUSE, reply
    if final == "refuse":
        reply.update(status="refused", reason=a["reason"], wait=a["wait"])
        return rise, PAUSE, reply
    reply.update({n: a[n] for n in ("charge", "volts", "limit", "temp")})
    why = (a["volts"] > txn["vmax"]) + 2 * (a["limit"] < txn["need"]) + 4 * (not 0 <= a["temp"] <= 45)
    yield from reaction(w, k, rise, "the OFFER")
    if why:
        what, fields = "PASS", [("kind", 1, 10), ("seal", 4, a["seal"]), ("why", 1, why)]
        reply.update(status="passed", why=why)
    else:
        grant = min(txn["want"], a["limit"])
        what, fields = "TAKE", [("kind", 1, 12), ("seal", 4, a["seal"]), ("grant", 3, grant)]
        reply.update(status="granted", grant=grant)
    rise, nibbles = yield from hear(w, k, what)
    expect(w, k, what, fields, nibbles)
    return rise, PAUSE, reply


def pack(w, txns):
    cases, damages = list(CASES), list(DAMAGES)
    w.rng.shuffle(cases)
    w.rng.shuffle(damages)
    for k, txn in enumerate(txns):
        yield from opening(w, k)
        w.log["open"] = k
        over, pause, reply = yield from one_exchange(w, k, txn, cases[k], damages)
        w.log["over"].append(over)
        w.log["pause"].append(pause)
        w.log["reply"].append(reply)
    yield from w.wait("TIE", 0)
    w.fail("exchange %d: the device pulled TIE low although this exchange was already over" % (len(txns) - 1))


def peers(w, txns):
    w.log.update(sent=[], over=[], pause=[], reply=[], open=-1)
    return [pack(w, txns)]


# ---- after the run ----
def check(w, txns, replies):
    k = len(w.log["over"])
    if k < len(txns):
        if w.log["open"] < k:
            w.fail("exchange %d: the device never started it" % k)
        w.fail("exchange %d: the device returned before the exchange was over" % k)

    sent = w.log["sent"]
    pulls = [t for t, d in w.drives["TIE"] if d == 0]
    if pulls != [s[0] for s in sent]:
        extra = [t for t in pulls if t not in {s[0] for s in sent}]
        k = sum(o < extra[0] for o in w.log["over"]) if extra else 0
        w.fail("exchange %d: the device pulled TIE low while the pack was pulling it" % min(k, len(txns) - 1))

    for n in U:
        if w.trace[n][0][1]:
            w.fail("exchange 0: lane %s was not at its idle level 0 after the setup" % n)
        rest = w.edges(n)
        for fall, rise, k, what in sent:
            rest = [e for e in rest if not fall <= e[0] <= rise]
            if w.level_at(n, rise):
                after = [e for e in rest if e[0] > rise]
                if not after:
                    w.fail("exchange %d: lane %s did not return to 0 after the %s" % (k, n, what))
                within(w, k, after[0][0] - rise, RELAX, "the relax of lane %s after the %s" % (n, what))
                rest.remove(after[0])
        if rest:
            k = sum(o < rest[0][0] for o in w.log["over"])
            w.fail("exchange %d: lane %s changed at tick %d, outside any message and relax"
                   % (min(k, len(txns) - 1), n, rest[0][0]))

    if len(replies) != len(txns):
        w.fail("exchange %d: transact returned nothing" % len(replies))
    for k, (got, good) in enumerate(zip(replies, w.log["reply"])):
        if not isinstance(got, dict):
            w.fail("exchange %d: transact must return a dict" % k)
        if set(got) != set(KEYS):
            w.fail("exchange %d: the returned dict must have exactly the keys %s" % (k, ", ".join(KEYS)))
        for key in KEYS:
            if got[key] != good[key] or type(got[key]) is not type(good[key]):
                w.fail("exchange %d: returned %s is %r, it must be %r" % (k, key, got[key], good[key]))
