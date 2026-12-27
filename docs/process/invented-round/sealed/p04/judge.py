"""Test of a Dramline device. The peer here is the cartridge."""

WIRES = {"LINE": "od"}
IDLE = {}
READY = None
MAX_TICKS = 1_200_000           # 8 * GIVE_UP, under 180,000 for all messages and answers, the rest for the user's pauses
TAIL = 3000

GRACE = 2
GIVE_UP = 100_000
STUCK = 1000                    # no run of a message is anywhere near this long
OPENER = (300, 320, 340)
CLOSER = (400, 420, 440)
REACTION = (80, 240, 480)
ANSWER = (100, 300, 900)
STEP, BASE, TOL = 40, 60, 8     # class c lasts BASE + c * STEP, give or take TOL

ASK, GRANT, PART, BARRED, TAKE, LEAVE, RECEIPT = 0x15, 0x21, 0x33, 0x41, 0x53, 0x61, 0x74
NAMES = {ASK: "ASK", TAKE: "TAKE", LEAVE: "LEAVE"}
CASES = ("grant", "grant", "above", "equal", "just_below", "below", "barred", "barred")


def two(v):
    return [v & 255, v >> 8]


def show(data):
    return " ".join("%02X" % b for b in data)


def stir(regs, data):
    p, q = regs
    for x in data:
        s = (p + x) & 255
        p = ((s << 3) | (s >> 5)) & 255
        q = ((q ^ p) * 5 + 1) & 255
    return p, q


def transactions(rng):
    out = []
    for i in range(len(CASES)):
        want = rng.randint(1000, 65535)
        least = rng.randint(300, want - 1)
        out.append({"bay": rng.randint(0, 255), "job": rng.randint(0, 65535), "want": want, "least": least})
    out[0].update(bay=255, want=65535)
    out[1].update(bay=0, want=3, least=2)
    rng.shuffle(out)
    return out


def quiet(w, k, why):
    """Until exchange k is asked for, nobody may touch LINE."""
    while w.txn < k:
        if (yield from w.change(("LINE", "*"))) == "LINE":
            w.fail(why)


def hear(w, k, t0, allowed, wrong, body, regs):
    """Receive a message of the device whose opener fell at t0. Returns (tick of its end, registers)."""
    name = NAMES[allowed]
    start = t0

    def run(what):
        nonlocal t0
        t = yield from w.edge("LINE", "any", STUCK)
        if t is None:
            w.fail("exchange %d: LINE stayed %s for more than %d ticks in the %s of the %s"
                   % (k, "high" if w.level("LINE") else "low", STUCK, what, name))
        length, t0 = t - t0, t
        return length

    def bounded(what, limits):
        length = yield from run(what)
        if not limits[0] - GRACE <= length <= limits[2] + GRACE:
            w.fail("exchange %d: the %s of the %s lasts %d ticks, allowed are %d to %d"
                   % (k, what, name, length, limits[0], limits[2]))

    yield from bounded("opener", OPENER)
    yield from bounded("anchor", (BASE - TOL, BASE, BASE + TOL))
    last, data, number = 0, [], 0
    want = [allowed] + body
    while len(data) < len(want) + 2:
        byte = 0
        for i in range(4):
            number += 1
            length = yield from run("data runs")
            c = max(0, min(4, (length - BASE + STEP // 2) // STEP))
            if abs(length - BASE - c * STEP) > TOL + GRACE:
                w.fail("exchange %d: data run %d of the %s lasts %d ticks, which fits none of the five classes"
                       % (k, number, name, length))
            if c == last:
                w.fail("exchange %d: data run %d of the %s has the same class as the run before" % (k, number, name))
            byte |= ((c - last - 1) % 5) << (2 * i)
            last = c
        data.append(byte)
        if len(data) == 1 and byte != allowed:
            if byte in (TAKE, LEAVE) and wrong:
                w.fail("exchange %d: %s, but it sent %s" % (k, wrong, NAMES[byte]))
            w.fail("exchange %d: the head byte of the %s is 0x%02X, it must be 0x%02X" % (k, name, byte, allowed))
    yield from bounded("closer", CLOSER)
    if data[:-2] != want:
        w.fail("exchange %d: the body of the %s is %s, it must be %s" % (k, name, show(data[1:-2]), show(body)))
    regs = stir(regs, want)
    if data[-2:] != list(regs):
        w.fail("exchange %d: the check bytes of the %s are %s, they must be %s"
               % (k, name, show(data[-2:]), show(regs)))
    w.log["own"].append((start, t0))
    return t0, regs


def say(w, k, data, regs):
    """Send a message of the peer. Returns (tick of its end, registers)."""
    regs = stir(regs, data)
    yield from w.sleep(w.span(*ANSWER) - 1)
    w.drive("LINE", 0)
    yield from w.sleep(w.span(*OPENER))
    w.release("LINE")
    yield from w.sleep(w.span(BASE - TOL, BASE, BASE + TOL))
    last, low = 0, True
    for b in list(data) + list(regs):
        for i in range(4):
            last = (last + 1 + ((b >> (2 * i)) & 3)) % 5
            if low:
                w.drive("LINE", 0)
            else:
                w.release("LINE")
            low = not low
            mid = BASE + last * STEP
            yield from w.sleep(w.span(mid - TOL, mid, mid + TOL))
    w.drive("LINE", 0)
    yield from w.sleep(w.span(*CLOSER))
    w.release("LINE")
    t = yield from w.edge("LINE", "rise", 20)
    if t is None:
        w.fail("exchange %d: the device holds LINE low at the end of a message of the peer" % k)
    return t, regs


def cartridge(w, txns):
    cases = list(CASES)
    w.rng.shuffle(cases)
    why = "before exchange 0: LINE went low before the device was asked to do anything"
    for k, txn in enumerate(txns):
        yield from quiet(w, k, why)
        yield from w.begun(k)
        w.log["begun"].append(w.t)
        t = yield from w.wait("LINE", 0, GIVE_UP + GRACE + 1)
        if t is None:
            w.fail("exchange %d: the ASK never came within %d ticks" % (k, GIVE_UP))
        body = [txn["bay"]] + two(txn["job"]) + two(txn["want"])
        t, regs = yield from hear(w, k, t, ASK, "", body, (0x5A, 0xC3))

        case, want, least = cases[k], txn["want"], txn["least"]
        lease = w.rng.randint(0, 255)
        if case == "barred":
            reason = w.rng.randint(0, 255)
            yield from say(w, k, [BARRED, reason], regs)
            w.log["expect"].append({"result": "barred", "reason": reason})
            why = "exchange %d: LINE went low after the BARRED, which must not be answered" % k
            continue
        if case == "grant":
            amount, result, head = want, "full", TAKE
            message, called = [GRANT, lease], "GRANT"
            wrong = "after a GRANT the device must send TAKE"
        else:
            amount = {"above": lambda: w.rng.randint(least, want - 1), "equal": lambda: least,
                      "just_below": lambda: least - 1, "below": lambda: w.rng.randint(0, least - 1)}[case]()
            result, head = "part", TAKE if amount >= least else LEAVE
            message, called = [PART, lease] + two(amount), "PART"
            wrong = "after a PART with offer %d and least %d the device must send %s" % (amount, least, NAMES[head])
        end, regs = yield from say(w, k, message, regs)

        t = yield from w.edge("LINE", "fall", 3000)
        if t is None:
            w.fail("exchange %d: no answer to the %s, the deadline is %d ticks" % (k, called, REACTION[2]))
        if t - end > REACTION[2] + GRACE:
            w.fail("exchange %d: the answer to the %s began after %d ticks, the deadline is %d"
                   % (k, called, t - end, REACTION[2]))
        if t - end < REACTION[0] - GRACE:
            w.fail("exchange %d: the answer to the %s began too early, after %d ticks instead of at least %d"
                   % (k, called, t - end, REACTION[0]))
        if head == LEAVE:
            yield from hear(w, k, t, LEAVE, wrong, [lease], regs)
            w.log["expect"].append({"result": "declined", "offer": amount})
            why = "exchange %d: LINE went low again after the LEAVE, which ends the exchange" % k
            continue
        t, regs = yield from hear(w, k, t, TAKE, wrong, [lease] + two(amount), regs)
        left, serial = w.rng.randint(0, 65535), w.rng.randint(0, 65535)
        yield from say(w, k, [RECEIPT] + two(left) + two(serial), regs)
        w.log["expect"].append({"result": result, "amount": amount, "left": left, "serial": serial})
        why = "exchange %d: LINE went low after the RECEIPT, which must not be answered" % k
    yield from quiet(w, len(txns), why)


def peers(w, txns):
    w.log.update(own=[], begun=[], expect=[])
    return [cartridge(w, txns)]


def check(w, txns, replies):
    begun, own, expect = w.log["begun"], w.log["own"], w.log["expect"]
    # the device may pull LINE low only inside its own messages
    drives = w.drives["LINE"]
    for i, (t, d) in enumerate(drives):
        if d != 0:
            continue
        end = drives[i + 1][0] if i + 1 < len(drives) else w.t
        if not any(a - 4 <= t and end <= b + 4 for a, b in own):
            k = max(0, sum(b <= t for b in begun) - 1)
            w.fail("exchange %d: the device pulled LINE low outside its own messages" % k)
    if len(expect) < len(txns):
        k = len(expect)
        started = k < len(begun) and any(a >= begun[k] for a, b in own)
        w.fail("exchange %d: %s" % (k, "it was not over on LINE when the run ended" if started
                                    else "the ASK never came"))
    if len(replies) != len(txns):
        w.fail("the device returned %d results for %d exchanges" % (len(replies), len(txns)))
    for k, (got, must) in enumerate(zip(replies, expect)):
        if got != must:
            w.fail("exchange %d: transact returned %r, it must be %r" % (k, got, must))
