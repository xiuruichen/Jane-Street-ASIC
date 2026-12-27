"""Test of a HOPLINK controller. The peer plays the dosing head."""

WIRES = {"D0": "out", "D1": "out", "D2": "out", "H0": "in", "H1": "in", "H2": "in"}
IDLE = {"H0": 0, "H1": 0, "H2": 0}
READY = None
MAX_TICKS = 1_200_000           # the sheet allows 1,190,000 up to the last return; TAIL and the setup come on top
TAIL = 3000

TX = ("D0", "D1", "D2")         # device -> head
RX = ("H0", "H1", "H2")         # head -> device
GRACE = 2
PATIENCE = 100_000
SKEW = 8
STEP_MIN, STEP_MAX = 56, 72

ORDER, AGAIN, GO, DROP, OFFER, REFUSE, REPORT = 0x1D, 0x2E, 0x47, 0x78, 0x93, 0xA5, 0xC6
FIELDS = {
    "ORDER": ("kind byte", "place", "dose, high byte", "dose, low byte"),
    "AGAIN": ("kind byte",),
    "GO": ("kind byte", "ticket", "margin"),
    "DROP": ("kind byte", "ticket", "excess, high byte", "excess, low byte"),
}
KEYS = ("status", "tries", "ticket", "load", "reason", "delivered", "temp")

# A case: (answers to the attempts, load against limit, what follows GO)
# answers: O sound offer, N sound refusal, X damaged answer, - silence
# after GO: P / M report with temp >= 0 / < 0, X damaged report, T foreign ticket, - silence
EXCHANGES = 12
RELEASED = (("O", "equal"), ("O", "under"), ("-O", "under"), ("XO", "under"))           # these lead to GO
ENDED = (("O", "over", ""), ("-O", "over", ""), ("XO", "over by one", ""),
         ("N", "under", ""), ("-N", "under", ""), ("XN", "under", ""))


def make_cases(rng):
    """Every run has all of RELEASED and ENDED, both signs of temp, a silence and a damaged frame after GO, and a
    second attempt that meets silence and one that meets damage. Only the variants in choice() differ between runs."""
    after = ["P", "M", "-", rng.choice("XT")]
    rng.shuffle(after)
    cases = [(a, rule, x) for (a, rule), x in zip(RELEASED, after)] + list(ENDED)
    cases.append((rng.choice(("--", "X-")), "under", ""))
    cases.append((rng.choice(("-X", "XX")), "under", ""))
    rng.shuffle(cases)
    return cases


def transactions(rng):
    return [{"chamber": rng.randint(0, 11), "grade": rng.randint(0, 3),
             "dose": rng.randint(1, 50000), "limit": rng.randint(1000, 60000)} for _ in range(EXCHANGES)]


def seal(body, seed):
    total = seed + sum((2 * i + 3) * b for i, b in enumerate(body))
    return list(body) + [250 - total % 251]


def path(data):
    """The states of a frame, one after the other."""
    out = [5]
    for b in data:
        for shift in (0, 2, 4, 6):
            out.append((out[-1] + 1 + (b >> shift & 3)) % 8)
    out.append(1 if out[-1] == 2 else (out[-1] + 6) % 8)
    out.append(0)
    return out


def state(w):
    return 4 * w.level("D2") + 2 * w.level("D1") + w.level("D0")


def moved(w, t0, t1):
    """Did the device change a wire in t0 <= tick < t1?"""
    return any(w.edges(n, t0, t1) for n in TX)


def quiet(w, k):
    """Until exchange k + 1 is asked for, the device must send nothing."""
    while w.txn <= k:
        name = yield from w.change(TX + ("*",))
        if name is not None and w.txn <= k:
            if k < 0:
                w.fail("before exchange 0: the device must not send anything before the first exchange")
            w.fail("exchange %d: the device must not send anything more, but %s changed" % (k, name))


def read(w, k, what):
    """Reads a device frame whose first edge is at this very tick. Returns (bytes, tick of the last edge)."""
    who = "exchange %d, %s: " % (k, what)
    start = t0 = w.t
    old, pairs, phase = 0, [], "head"
    while True:
        yield from w.until(t0 + SKEW + GRACE)
        last = t0
        for n in TX:
            es = w.edges(n, t0, w.t + 1)
            if len(es) > 1:
                w.fail(who + "%s changes more than once within one symbol" % n)
            if es:
                last = max(last, es[0][0])
        new = state(w)
        step = (new - old) % 8
        if phase == "head":
            if step != 5:
                w.fail(who + "the frame must begin with the Head mark (state 5), but the state is %d" % new)
            phase = "data"
        elif phase == "home":
            if new != 0:
                w.fail(who + "the state after the Tail mark must be 0 (Home), but it is %d" % new)
            w.log["frames"].append((start, last))
            break
        elif 1 <= step <= 4:
            pairs.append(step - 1)
            if len(pairs) > 96:
                w.fail(who + "the frame does not end")
        elif step == (7 if old == 2 else 6):
            phase = "home"
        else:
            w.fail(who + "step %d from state %d is not allowed after %d bit pairs" % (step, old, len(pairs)))
        old = new
        name = yield from w.change(TX, t0 + STEP_MAX + GRACE + 1 - w.t)
        gap = w.t - t0
        if name is None or gap > STEP_MAX + GRACE:
            w.fail(who + "a symbol interval is longer than %d ticks" % STEP_MAX)
        if gap < STEP_MIN - GRACE:
            w.fail(who + "a symbol interval is only %d ticks instead of at least %d, or the skew is above %d"
                   % (gap, STEP_MIN, SKEW))
        t0 = w.t
    if len(pairs) % 4:
        w.fail(who + "%d bit pairs are not a whole number of bytes" % len(pairs))
    data = [sum(p << 2 * j for j, p in enumerate(pairs[i:i + 4])) for i in range(0, len(pairs), 4)]
    return data, last


def compare(w, k, what, got, want):
    who = "exchange %d: " % k
    if not got or got[0] != want[0]:
        w.fail(who + "%s was due, but the kind byte is %s instead of 0x%02X"
               % (what, "0x%02X" % got[0] if got else "missing", want[0]))
    if len(got) != len(want):
        w.fail(who + "%s has %d bytes instead of %d, check byte included" % (what, len(got), len(want)))
    for name, g, v in zip(FIELDS[what], got, want):
        if g != v:
            w.fail(who + "wrong field in %s (%s): %d instead of %d" % (what, name, g, v))
    if got[-1] != want[-1]:
        w.fail(who + "the check byte of %s is %d instead of %d" % (what, got[-1], want[-1]))


def due(w, k, what, want, base, lo, hi, since):
    """The device's next frame must begin lo..hi ticks after tick base. Returns the tick of its last edge."""
    text = "exchange %d: %s must begin between %d and %d ticks after the last edge of %s" % (k, what, lo, hi, since)
    if moved(w, base + 1, w.t + 1):
        w.fail(text + ", but it came sooner")
    name = yield from w.change(TX, base + hi + GRACE + 1 - w.t)
    if name is None or w.t - base > hi + GRACE:
        w.fail(text + ", but nothing came in time")
    if w.t - base < lo - GRACE:
        w.fail(text + ", but it came after %d" % (w.t - base))
    got, end = yield from read(w, k, what)
    compare(w, k, what, got, want)
    return end


def answer(w, k, data, end):
    """Sends a frame of the head after the device's frame that ended at tick end. Returns the tick of its last edge."""
    tick = end + w.span(100, 300, 600) - 1              # a level driven now is on the wire one tick later
    old = 0
    for new in path(data):
        wires = [i for i in range(3) if (old ^ new) >> i & 1]
        w.rng.shuffle(wires)
        plan = sorted((w.span(0, 4, SKEW) if j else 0, i) for j, i in enumerate(wires))
        for late, i in plan:
            yield from w.until(tick + late)
            w.drive(RX[i], new >> i & 1)
        old = new
        tick += w.span(52, 64, 80)
    yield from w.sleep(1)
    if moved(w, end + 1, w.t + 1):
        w.fail("exchange %d: the device must not send anything while the head's answer is due or under way" % k)
    return w.t


def damage(w, data, first):
    """Alters one bit pair of one byte; the check byte can never fit afterwards."""
    data = list(data)
    data[w.rng.randint(first, len(data) - 1)] ^= w.rng.randint(1, 3) << 2 * w.rng.randint(0, 3)
    return data


def head(w, txns):
    rng = w.rng
    cases = make_cases(rng)
    w.log.update(frames=[], want=[], ended=0)
    if state(w) != 0:
        w.fail("after setup: D0, D1 and D2 must be at 0")
    for k, txn in enumerate(txns):
        yield from quiet(w, k - 1)
        yield from w.begun(k)
        answers, rule, after = cases[k]
        limit = txn["limit"]
        load = {"under": rng.randint(0, limit), "equal": limit, "over by one": limit + 1,
                "over": rng.randint(limit + 300, 65535)}[rule]
        ticket = rng.randint(0, 255)
        offer = [OFFER, ticket, load >> 8, load & 255]
        reason = rng.randint(0, 255)
        refusal = [REFUSE, reason]
        res = dict.fromkeys(KEYS)
        res["tries"] = 1
        w.log["want"].append(res)

        if state(w) == 0:
            name = yield from w.change(TX, PATIENCE)
            if name is None:
                w.fail("exchange %d: no ORDER within %d ticks" % (k, PATIENCE))
        order = seal([ORDER, 16 * txn["grade"] + txn["chamber"], txn["dose"] >> 8, txn["dose"] & 255], 90)
        got, end = yield from read(w, k, "ORDER")
        compare(w, k, "ORDER", got, order)
        seed, over = order[-1], 0

        for j, a in enumerate(answers):
            if a == "-":
                if j:
                    res["status"] = "silent"
                    break
                end = yield from due(w, k, "ORDER", order, end, 800, 1000, "the unanswered ORDER")
                res["tries"] = 2
            elif a == "X":
                # the damaged offer of the cases "XO" keeps its kind byte
                body = refusal if "N" in answers else offer
                over = yield from answer(w, k, damage(w, seal(body, seed), 1 if answers == "XO" else 0), end)
                if j:
                    res["status"] = "garbled"
                    break
                want = seal([AGAIN], order[-1])
                end = yield from due(w, k, "AGAIN", want, over, 20, 120, "the damaged answer")
                seed = want[-1]
                res["tries"] = 2
            elif a == "N":
                res["status"], res["reason"] = "refused", reason
                yield from answer(w, k, seal(refusal, seed), end)
            else:
                sent = seal(offer, seed)
                over = yield from answer(w, k, sent, end)
                res["ticket"], res["load"] = ticket, load
                if load > limit:
                    want = seal([DROP, ticket, load - limit >> 8, load - limit & 255], sent[-1])
                    yield from due(w, k, "DROP", want, over, 20, 120, "the OFFER")
                    res["status"] = "dropped"
                else:
                    want = seal([GO, ticket, (limit - load) // 256], sent[-1])
                    end = yield from due(w, k, "GO", want, over, 20, 120, "the OFFER")
                    seed = want[-1]

        if after:
            given = rng.randint(0, 50000)
            temp = rng.randint(-128, -1) if after == "M" else rng.randint(0, 127)
            shown = ticket ^ rng.randint(1, 255) if after == "T" else ticket
            report = seal([REPORT, shown, given >> 8, given & 255, temp & 255], seed)
            res["status"] = "unsure"
            if after == "X":
                report = damage(w, report, 0)
            if after != "-":
                yield from answer(w, k, report, end)
            if after in ("P", "M"):
                res["status"], res["delivered"], res["temp"] = "done", given, temp
        w.log["ended"] = k + 1
    yield from quiet(w, len(txns) - 1)


def peers(w, txns):
    return [head(w, txns)]


def check(w, txns, replies):
    if w.log["ended"] < len(txns):
        w.fail("exchange %d was never completed on the wires" % w.log["ended"])
    frames = w.log["frames"]
    for n in TX:
        for t, _ in w.edges(n):
            if not any(a <= t <= b for a, b in frames):
                w.fail("at %.2f us: %s changes outside of every frame" % (t / 60, n))
    if len(replies) != len(txns):
        w.fail("there are %d return values for %d exchanges" % (len(replies), len(txns)))
    for k, (got, want) in enumerate(zip(replies, w.log["want"])):
        if type(got) is not dict or set(got) != set(KEYS):
            w.fail("exchange %d: transact must return a dict with exactly the keys of the sheet, but returned %r" % (k, got))
        for key in KEYS:
            if type(got[key]) is not type(want[key]) or got[key] != want[key]:
                w.fail("exchange %d: transact returned %r for \"%s\" instead of %r" % (k, got[key], key, want[key]))
