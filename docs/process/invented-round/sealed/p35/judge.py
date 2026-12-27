"""Test for PLEDGE: plays the cartridge (peer) against a controller (device under test)."""
from wires import Fail  # noqa: F401  (raised through w.fail)

WIRES = {"CK": "out", "DQ": "bidir0"}
IDLE = {}
READY = None
MAX_TICKS = 1_200_000
TAIL = 4000

G = 2                               # grace in ticks
GIVE_UP = 150_000
QUIET_TOTAL = 700_000               # all time outside exchanges; 12 exchanges of < 35_000 and TAIL still fit in MAX_TICKS
LEVEL = (50, 70)                    # length of every clock level inside a frame
STABLE = 15                         # DQ is steady this long before and after each clock edge
LEAD = (30, 200)                    # device takes DQ this long before its first rise
LET_GO = (20, 60)                   # device releases DQ after its last fall
START = (100, 300)                  # DQ beckons -> first rise
REPLY = (120, 420)                  # last fall of the peer's frame -> first rise of the reply
REPEAT = (2400, 3000)               # last fall of the unanswered ASK -> first rise of the repeated ASK
FREE_REPLY, FREE_SILENT = 60, 2100  # earliest moment to take DQ again
GAP, GAP_SILENT = 300, 2400         # quiet time before the next exchange

ASK, ASK2, AGAIN, SEAL, DROP = 0x35, 0x36, 0x17, 0x5A, 0x69
OFFER, REFUSE, RECEIPT = 0xB4, 0x8D, 0xE2
ORDER = (7, 0, 6, 1, 5, 2, 4, 3)    # bit numbers in the order in which they are on the wire
POLY, START_DEVICE, START_PEER = 0x0163, 0x51E7, 0xAE18
MAX_BYTES = 10

# (answers to the ASK and its second chance, kind of offer, what follows the SEAL)
CASES = [
    (("offer",), "edge", "good"),
    (("offer",), "small", None),
    (("bad", "offer"), "slow", None),
    (("bad", "refuse"), None, None),
    (("mute", "offer"), "fine", "bad"),
    (("mute", "mute"), None, None),
    (("bad", "offer"), "both", None),
    (("bad", "bad"), None, None),
    (("mute", "bad"), None, None),
    (("bad", "mute"), None, None),
    (("offer",), "fine", "mute"),
    (("offer",), "fine", "bad"),
]
DAMAGES = ["check", "hinge", "tag", "length", "endless", "kind", "short kind"]     # one for each "bad" in the answers
RECEIPT_DAMAGES = ["check", "hinge", "tag", "length", "refuse"]                    # one of these, and always "kind"


def le(v):
    return [v & 255, v >> 8]


def crc(data, reg):
    for byte in data:
        for n in ORDER:
            top = (reg >> 15) ^ (byte >> n & 1)
            reg = (reg << 1) & 0xFFFF
            if top:
                reg ^= POLY
    return reg


def hexa(data):
    return " ".join("%02X" % b for b in data) or "nothing"


def transactions(rng):
    out = []
    for tag in rng.sample(range(256), len(CASES)):
        amount = rng.randint(200, 65535)
        out.append({"tag": tag, "well": rng.randint(0, 255), "amount": amount,
                    "least": rng.randint(100, amount), "most": rng.randint(1000, 60000)})
    return out


def segments(w):
    """[start, end] of every time in which the device drives DQ; end is None if it still does."""
    out, on = [], False
    for t, d in w.drives["DQ"]:
        if d is not None and not on:
            out.append([t, None])
            on = True
        elif d is None and on:
            out[-1][1] = t
            on = False
    return out


def listen(w, k, name, first, body, free):
    """Take one frame of the device whose first rise was at tick ``first``. Returns the tick of its last fall."""
    who = "exchange %d, %s frame: " % (k, name)
    edges, data = [first], []
    while True:
        bits = []
        for i in range(10):
            if data or i:
                t = yield from w.edge("CK", "any", edges[-1] + LEVEL[1] + G + 1 - w.t)
                if t is None or t - edges[-1] > LEVEL[1] + G:
                    w.fail(who + "a clock level lasted longer than %d ticks, or the frame stopped before its end" % LEVEL[1])
                if t - edges[-1] < LEVEL[0] - G:
                    w.fail(who + "a clock level lasted %d ticks, the minimum is %d" % (t - edges[-1], LEVEL[0]))
                edges.append(t)
            bits.append(w.level("DQ"))
        data.append(sum(b << n for b, n in zip(bits, ORDER)))
        if bits[8] == bits[9]:
            w.fail(who + "the two hinge bits after byte %d are equal" % (len(data) - 1))
        if bits[8]:
            break
        if len(data) == MAX_BYTES:
            w.fail(who + "no end mark in the hinge after %d bytes" % MAX_BYTES)
    last = edges[-1]
    yield from w.until(last + LET_GO[1] + G + 2)

    seg = [s for s in segments(w) if s[0] <= first and (s[1] is None or s[1] > first)]
    if not seg:
        w.fail(who + "the device does not drive DQ at the first rise of CK")
    start, end = seg[0]
    if end is not None and end < last + LET_GO[0] - G:
        w.fail(who + "the device let go of DQ earlier than %d ticks after the last fall of CK" % LET_GO[0])
    if end is None or end > last + LET_GO[1] + G:
        w.fail(who + "the device did not let go of DQ within %d ticks after the last fall of CK" % LET_GO[1])
    if first - start < LEAD[0] - G:
        w.fail(who + "DQ was taken %d ticks before the first rise of CK, the minimum is %d" % (first - start, LEAD[0]))
    if first - start > LEAD[1] + G:
        w.fail(who + "DQ was taken %d ticks before the first rise of CK, the maximum is %d" % (first - start, LEAD[1]))
    if free is not None and start < free - G:
        w.fail(who + "the device took DQ %d ticks too early after the frame before" % (free - start))
    changes = [t for t, _ in w.edges("DQ", start, last + STABLE)]
    for e in edges:
        if any(e - STABLE + G < c < e + STABLE - G for c in changes):
            w.fail(who + "DQ changed less than %d ticks before or after an edge of CK" % STABLE)
    if w.edges("CK", last + 1):
        w.fail(who + "CK moved again right after the last hinge")

    if data[:-2] != body:
        w.fail(who + "it should carry %s before the check field, but it carries %s" % (hexa(body), hexa(data[:-2])))
    want = le(crc(body, START_DEVICE))
    if data[-2:] != want:
        w.fail(who + "the check field should be %s on the wire, but it is %s" % (hexa(want), hexa(data[-2:])))
    w.log["starts"].append(start)
    return last


def speak(w, k, name, last, data, broken=None, endless=False):
    """Beckon and send a frame. broken: (byte index, value of both hinge bits). Returns the tick of the last fall."""
    who = "exchange %d, %s frame: " % (k, name)
    bits = []
    for i, byte in enumerate(data):
        bits += [byte >> n & 1 for n in ORDER]
        if broken and broken[0] == i:
            bits += [broken[1]] * 2
            break
        end = int(i == len(data) - 1 and not endless)
        bits += [end, 1 - end]
    assert bits[0] == 1
    yield from w.until(last + w.span(200, 900, 1800) - 1)
    if w.edges("CK", last + 1):
        w.fail(who + "CK moved before the peer had raised DQ")
    w.drive("DQ", 1)
    up = w.t + 1
    t = yield from w.edge("CK", "rise", up + START[1] + G + 1 - w.t)
    if t is None or t - up > START[1] + G:
        w.fail(who + "CK did not start within %d ticks after the peer raised DQ" % START[1])
    if t - up < START[0] - G:
        w.fail(who + "CK started %d ticks after the peer raised DQ, the minimum is %d" % (t - up, START[0]))
    for bit in bits[1:]:
        yield from w.sleep(w.span(6, 12, 18) - 1)
        w.drive("DQ", bit)
        n = yield from w.edge("CK", "any", t + LEVEL[1] + G + 1 - w.t)
        if n is None or n - t > LEVEL[1] + G:
            w.fail(who + "a clock level lasted longer than %d ticks, or CK stopped before the end" % LEVEL[1])
        if n - t < LEVEL[0] - G:
            w.fail(who + "a clock level lasted %d ticks, the minimum is %d" % (n - t, LEVEL[0]))
        t = n
    yield from w.sleep(w.span(6, 20, 40) - 1)
    w.release("DQ")
    return t


def spoil(w, k, name, last, tag, good, how):
    """Send a damaged version of the message ``good`` (without check field)."""
    rng = w.rng
    near = lambda kind: [kind ^ 1 << n for n in range(7)]       # unknown kinds; b7 stays 1 for the beckon
    seal = lambda m: m + le(crc(m, START_PEER))
    data, broken = seal(good), None
    if how == "check":
        data[rng.randint(1, len(data) - 1)] ^= 1 << rng.randint(0, 7)
    elif how == "hinge":
        broken = (rng.randint(0, len(data) - 1), rng.randint(0, 1))
    elif how == "tag":
        data = seal([good[0], tag ^ rng.randint(1, 255)] + good[2:])
    elif how == "length":
        data = seal(rng.choice([good[:-2], [REFUSE, tag, rng.randint(0, 255), rng.randint(0, 255)]]))
    elif how == "kind":             # only the kind is wrong: length, tag, check field and hinges are right
        known = [OFFER, REFUSE] if good[0] == RECEIPT else [RECEIPT]
        data = seal([rng.choice(near(good[0]) + known)] + good[1:])
    elif how == "short kind":       # the same with the length of a REFUSE
        data = seal([rng.choice(near(REFUSE) + [RECEIPT]), tag, rng.randint(0, 255)])
    elif how == "refuse":           # a faultless REFUSE where only a RECEIPT is expected
        data = seal([REFUSE, tag, rng.randint(0, 255)])
    return (yield from speak(w, k, name, last, data, broken, how == "endless"))


def reply_start(w, k, name, last):
    t = yield from w.wait("CK", 1, last + REPLY[1] + G + 1 - w.t)
    if t is None or t - last > REPLY[1] + G:
        w.fail("exchange %d: the %s frame did not begin within %d ticks after the last fall of the peer's frame"
               % (k, name, REPLY[1]))
    if t - last < REPLY[0] - G:
        w.fail("exchange %d: CK rose %d ticks after the last fall of the peer's frame, the minimum before the %s frame is %d"
               % (k, t - last, name, REPLY[0]))
    return t


def quiet(w, upto):
    """No clock edge after the end of the exchange that was finished last."""
    if w.log["ends"]:
        k, tick, _, why = w.log["ends"][-1]
        if w.edges("CK", tick + 1, upto):
            w.fail("exchange %d: CK moved again after %s" % (k, why))
    elif w.edges("CK", 0, upto):
        w.fail("CK moved before the first exchange was asked for")


def exchange(w, k, x, case, damages, receipt_damages, last):
    """Everything after the first ASK. Returns (end tick, quiet time, reason, expected return value)."""
    steps, sort, after = case
    rng, tag = w.rng, x["tag"]
    ask = [tag, x["well"]] + le(x["amount"])
    res = {"state": None, "second": 0, "amount": None, "wait": None, "given": None, "left": None, "reason": None}

    amount, wait = rng.randint(x["least"], x["amount"]), rng.randint(0, x["most"])
    if sort == "edge":
        amount, wait = x["least"], x["most"]
    if sort == "small":
        amount, wait = rng.choice([x["least"] - 1, rng.randint(0, x["least"] - 1)]), x["most"]
    if sort == "slow":
        amount, wait = x["least"], rng.choice([x["most"] + 1, rng.randint(x["most"] + 1, 65535)])
    if sort == "both":
        amount, wait = rng.randint(0, x["least"] - 1), rng.randint(x["most"] + 1, 65535)
    token = rng.randint(0, 65535)
    offer = [OFFER, tag] + le(amount) + le(wait) + le(token)

    for i, step in enumerate(steps):
        if step == "mute":
            if i:
                res["state"] = "silent"
                return last, GAP_SILENT, "the second silence, which ends the exchange", res
            t = yield from w.wait("CK", 1, last + REPEAT[1] + G + 1 - w.t)
            if t is None or t - last > REPEAT[1] + G:
                w.fail("exchange %d: the peer was silent, but no repeated ASK began within %d ticks" % (k, REPEAT[1]))
            if t - last < REPEAT[0] - G:
                w.fail("exchange %d: the repeated ASK began %d ticks after the first one, the minimum is %d"
                       % (k, t - last, REPEAT[0]))
            last = yield from listen(w, k, "repeated ASK", t, [ASK2] + ask, last + FREE_SILENT)
            res["second"] = 1
        elif step == "bad":
            last = yield from spoil(w, k, "damaged answer", last, tag, offer, damages.pop())
            if i:
                res["state"] = "garbled"
                return last, GAP, "the second chance was used up by a damaged frame", res
            t = yield from reply_start(w, k, "AGAIN", last)
            last = yield from listen(w, k, "AGAIN", t, [AGAIN, tag], last + FREE_REPLY)
            res["second"] = 1
        elif step == "refuse":
            reason = rng.randint(0, 255)
            data = [REFUSE, tag, reason]
            last = yield from speak(w, k, "REFUSE", last, data + le(crc(data, START_PEER)))
            res.update(state="refused", reason=reason)
            return last, GAP, "the REFUSE frame, which must not be answered", res

    last = yield from speak(w, k, "OFFER", last, offer + le(crc(offer, START_PEER)))
    res.update(amount=amount, wait=wait)
    cause = (amount < x["least"]) + 2 * (wait > x["most"])
    if cause:
        t = yield from reply_start(w, k, "DROP", last)
        last = yield from listen(w, k, "DROP", t, [DROP, tag, cause], last + FREE_REPLY)
        res["state"] = "declined"
        return last, GAP, "the DROP frame, which ends the exchange", res
    t = yield from reply_start(w, k, "SEAL", last)
    last = yield from listen(w, k, "SEAL", t, [SEAL, tag] + le((token + amount) & 0xFFFF), last + FREE_REPLY)
    if after == "mute":
        res["state"] = "unsure"
        return last, GAP_SILENT, "a SEAL without a RECEIPT, which must not be repeated", res
    given, left = rng.randint(0, amount), rng.randint(0, 65535)
    receipt = [RECEIPT, tag] + le(given) + le(left)
    if after == "bad":
        last = yield from spoil(w, k, "damaged RECEIPT", last, tag, receipt, receipt_damages.pop())
        res["state"] = "unsure"
        return last, GAP, "a damaged RECEIPT, which must not be answered", res
    last = yield from speak(w, k, "RECEIPT", last, receipt + le(crc(receipt, START_PEER)))
    res.update(state="done", given=given, left=left)
    return last, GAP, "the RECEIPT frame, which must not be answered", res


def cartridge(w, txns):
    plan, damages = list(CASES), list(DAMAGES)
    w.rng.shuffle(plan)
    w.rng.shuffle(damages)
    receipt_damages = ["kind", w.rng.choice(RECEIPT_DAMAGES)]
    w.rng.shuffle(receipt_damages)
    waited = 0
    for k, x in enumerate(txns):
        yield from w.begun(k)
        quiet(w, w.t)
        if w.level("CK"):
            w.fail("exchange %d: CK is not at its idle level 0 at the start" % k)
        t = yield from w.wait("CK", 1, GIVE_UP)
        if t is None:
            w.fail("exchange %d: no ASK within %d ticks" % (k, GIVE_UP))
        if w.log["ends"]:
            _, tick, gap, _ = w.log["ends"][-1]
            if t - tick < gap - G:
                w.fail("exchange %d: it began %d ticks after the last edge of the exchange before, the minimum is %d"
                       % (k, t - tick, gap))
        waited += t - (w.log["ends"][-1][1] if w.log["ends"] else 0)
        if waited > QUIET_TOTAL + G:
            w.fail("exchange %d: the quiet times of the run add up to %d ticks, the maximum is %d" % (k, waited, QUIET_TOTAL))
        last =yield from listen(w, k, "ASK", t, [ASK, x["tag"], x["well"]] + le(x["amount"]), None)
        end, gap, why, res = yield from exchange(w, k, x, plan[k], damages, receipt_damages, last)
        w.log["ends"].append((k, end, gap, why))
        w.log["want"].append(res)


def peers(w, txns):
    w.log.update(ends=[], want=[], starts=[])
    return [cartridge(w, txns)]


def check(w, txns, replies):
    want = w.log["want"]
    if len(want) < len(txns):
        w.fail("exchange %d was not completed on the wires" % len(want))
    quiet(w, w.t + 1)
    if w.level("CK"):
        w.fail("CK is not at its idle level 0 at the end")
    extra = [s for s, _ in segments(w) if s not in w.log["starts"]]
    if extra:
        w.fail("at tick %d the device took DQ without sending a frame" % extra[0])
    if len(replies) != len(txns):
        w.fail("%d results for %d exchanges" % (len(replies), len(txns)))
    for k, (got, exp) in enumerate(zip(replies, want)):
        if not isinstance(got, dict):
            w.fail("exchange %d: transact returned %r, which is not a dict" % (k, got))
        if set(got) != set(exp):
            w.fail("exchange %d: transact returned the keys %s, the sheet asks for %s"
                   % (k, sorted(map(str, got)), sorted(exp)))
        for key in exp:
            if got[key] != exp[key]:
                w.fail("exchange %d: transact returned %s = %r, right is %r" % (k, key, got[key], exp[key]))
