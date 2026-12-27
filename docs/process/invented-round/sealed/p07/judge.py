"""Test of the LARDER link: plays the dosing machine and judges the cartridge."""

WIRES = {"STEP": "in", "ECHO": "out", "READY": "out", "A": "od", "B": "od"}
IDLE = {"STEP": 0}
READY = "READY"
MAX_TICKS = 1_200_000
TAIL = 3000

GRACE = 2
ECHO_MAX = 240          # STEP edge to ECHO edge
REPLY_MAX = 480         # the same in step 11
SETTLE = 30             # A and B settled before ECHO, steps 11 to 20
READY_MAX = 240         # first STEP edge to READY low

KINDS = ("LOOK", "DRAW", "TELL")
CASES = ("full", "exact", "part", "part", "none", "zero", "above", "equal", "below", "tell", "tell")
LEVELS = {0: (0, 1), 1: (1, 0), 2: (0, 0), None: (1, 1)}
DIGIT = {v: k for k, v in LEVELS.items()}


def digits(value, count):
    out = []
    for _ in range(count):
        out.append(value % 3)
        value //= 3
    return out


def run_sum(s, ds):
    for x in ds:
        s = (2 * s + x + 1) % 27
    return s


def transactions(rng):
    out = []
    for _ in CASES:
        reserve = rng.randint(20, 200)
        stock = [rng.randint(0, reserve), rng.randint(reserve + 2, 241), rng.randint(reserve + 2, 241)]
        rng.shuffle(stock)
        out.append({"stock": stock, "reserve": reserve})
    return out


def make_request(rng, case, txn):
    """(kind, slot, number) that brings about this case with the values of this exchange."""
    stock, reserve = txn["stock"], txn["reserve"]
    rich = [i for i in range(3) if stock[i] > reserve]
    if case == "tell":
        return 2, rng.randrange(3), rng.randint(0, 242)
    if case in ("none", "zero"):        # nothing is free; a DRAW of 0 is granted all the same
        slot = rng.choice([i for i in range(3) if stock[i] <= reserve])
        return 1, slot, rng.randint(1, 242) if case == "none" else 0
    if case in ("full", "exact", "part"):
        slot = rng.choice(rich)
        free = stock[slot] - reserve
        number = {"full": rng.randint(0, free - 1), "exact": free, "part": rng.randint(free + 1, 242)}[case]
        return 1, slot, number
    if case == "above":
        slot = rng.choice([i for i in range(3) if stock[i] > 0])
        return 0, slot, rng.randint(0, stock[slot] - 1)
    slot = rng.randrange(3)
    return 0, slot, stock[slot] if case == "equal" else rng.randint(stock[slot] + 1, 242)


def decide(kind, slot, number, txn):
    have = txn["stock"][slot] if kind != 2 else 0
    if kind == 2:
        return None, None
    if kind == 0:
        return (0 if have > number else 1 if have == number else 2), have
    free = max(0, have - txn["reserve"])
    if number <= free:
        return 0, number
    return (1, free) if free else (2, 0)


def peers(w, txns):
    cases = list(CASES)
    w.rng.shuffle(cases)
    w.log["begin"] = {}
    w.log["runs"] = []          # one dict per exchange that is over on the wires
    return [clerk(w, txns), machine(w, txns, cases)]


def clerk(w, txns):
    """Notes when the user asked for each exchange."""
    for k in range(len(txns)):
        while w.txn < k:
            yield ("c", ("*",), None)
        w.log["begin"][k] = w.t


def put(w, digit):
    for name, level in zip("AB", LEVELS[digit]):
        if level:
            w.release(name)
        else:
            w.drive(name, 0)


def last_echo(w, k, timeout):
    """Waits for the ECHO edge of the farewell and watches tick by tick that transact does not return before it."""
    end, early = w.t + timeout, None
    while w.t < end:
        t = yield from w.edge("ECHO", "any", 1)
        if t is not None:
            if early is not None and early < t - GRACE:
                w.fail("exchange %d: transact returned before the farewell step was over" % k)
            return t
        if early is None and w.done >= k:
            early = w.t
    return None


def step(w, k, n, run, last=False):
    """Changes STEP and waits for ECHO. Returns the tick of the ECHO edge."""
    if last and w.done >= k:
        w.fail("exchange %d: transact returned before the farewell step was over" % k)
    if w.level("ECHO") != (n - 1) % 2:
        w.fail("exchange %d, before step %d: ECHO changed without a STEP edge" % (k, n))
    limit = REPLY_MAX if n == 11 else ECHO_MAX
    w.drive("STEP", n % 2)
    s = w.t + 1
    run["steps"].append(s)
    if last:
        t = yield from last_echo(w, k, limit + 3000)
    else:
        t = yield from w.edge("ECHO", "any", limit + 3000)
    if t is None:
        w.fail("exchange %d, step %d: no ECHO edge after the STEP edge, the limit is %d ticks" % (k, n, limit))
    if t - s > limit + GRACE:
        w.fail("exchange %d, step %d: ECHO came %d ticks after STEP, the limit is %d" % (k, n, t - s, limit))
    run["echoes"].append(t)
    return t


def settled(w, k, n, t):
    for name in "AB":
        late = w.edges(name, t - SETTLE + GRACE + 1, t + 1)
        if late:
            w.fail("exchange %d, step %d: %s was stable for only %d ticks before the ECHO edge, the minimum is %d"
                   % (k, n, name, t - late[-1][0], SETTLE))


def machine(w, txns, cases):
    for k, txn in enumerate(txns):
        kind, slot, number = make_request(w.rng, cases[k], txn)
        body = [kind, slot] + digits(number, 5)
        s = run_sum(7, body)
        verdict, value = decide(kind, slot, number, txn)
        run = {"steps": [], "echoes": [], "kind": kind,
               "result": {"kind": KINDS[kind], "slot": slot, "number": number, "verdict": verdict, "value": value}}

        yield from w.begun(k)
        yield from w.sleep(w.span(100, 400, 2000) - 1)      # a driven level is on the wire one tick later
        for n, x in enumerate(body + digits(26 - s, 3), 1):
            put(w, x)
            yield from w.sleep(w.span(30, 50, 120))
            yield from step(w, k, n, run)
            if any(w.drives[name][-1][1] is not None for name in "AB"):
                w.fail("exchange %d, step %d: the device pulls A or B during the request" % (k, n))
            yield from w.sleep(w.span(20, 50, 200) - 1)
        put(w, None)
        yield from w.sleep(w.span(30, 50, 120))

        last = 12 if kind == 2 else 20
        got = []
        for n in range(11, last + 1):
            t = yield from step(w, k, n, run, n == last)
            x =DIGIT[w.level("A"), w.level("B")]
            if kind == 2 and x is not None:
                w.fail("exchange %d, step %d: a TELL must not be answered, but A or B is low" % (k, n))
            settled(w, k, n, t)
            if n == last:
                if x is not None:
                    w.fail("exchange %d, step %d: A and B must be let go in the farewell step" % (k, n))
                break
            if kind != 2:
                if x is None:
                    w.fail("exchange %d, step %d: no reply digit, A and B are both high" % (k, n))
                got.append(x)
            if n == 19:
                judge_reply(w, k, got, verdict, value, s)
            yield from w.sleep(w.span(40, 80, 300) - 1)     # the STEP edge is on the wire one tick later
            for name in "AB":
                if w.edges(name, t + 1, w.t + 1 - GRACE):
                    w.fail("exchange %d, step %d: %s changed before the next STEP edge" % (k, n, name))
        w.log["runs"].append(run)


def judge_reply(w, k, got, verdict, value, s):
    right = [verdict] + digits(value, 5)
    if got[:6] != right:
        seen = sum(x * 3 ** i for i, x in enumerate(got[1:6]))
        w.fail("exchange %d: the reply has verdict %d and value %d, it should have verdict %d and value %d"
               % (k, got[0], seen, verdict, value))
    check_right = 26 - run_sum(s, right)
    check_seen = sum(x * 3 ** i for i, x in enumerate(got[6:9]))
    if check_seen != check_right:
        w.fail("exchange %d: the reply check is %d, it should be %d" % (k, check_seen, check_right))


def check(w, txns, replies):
    runs = w.log["runs"]
    if len(runs) < len(txns):
        w.fail("exchange %d never took place completely on the wires" % len(runs))

    for name in ("ECHO", "READY"):
        if w.trace[name][0][1] != 0:
            w.fail("before exchange 0: %s is not at its idle level 0 after setup" % name)

    if [t for t, _ in w.edges("ECHO")] != [t for run in runs for t in run["echoes"]]:
        w.fail("ECHO has extra edges that acknowledge no STEP edge")

    ready = w.edges("READY")
    for k, run in enumerate(runs):
        pair = ready[2 * k:2 * k + 2]
        if len(pair) < 2:
            w.fail("exchange %d: READY did not rise once and fall once" % k)
        rise, fall, first = pair[0][0], pair[1][0], run["steps"][0]
        if rise < w.log["begin"][k] - GRACE:
            w.fail("exchange %d: READY rose before transact was called" % k)
        if fall < first - GRACE:
            w.fail("exchange %d: READY fell before the first STEP edge" % k)
        if fall > first + READY_MAX + GRACE:
            w.fail("exchange %d: READY fell %d ticks after the first STEP edge, the limit is %d"
                   % (k, fall - first, READY_MAX))
    if len(ready) != 2 * len(runs):
        w.fail("after exchange %d: READY changed again without a new exchange" % (len(runs) - 1))

    # the device may pull A and B only from step 11 to the farewell of a LOOK or DRAW
    windows = [(run["steps"][10] - GRACE, run["echoes"][-1]) for run in runs if run["kind"] != 2]
    for name in "AB":
        log = w.drives[name]
        for i, (t, level) in enumerate(log):
            if level is None:
                continue
            end = log[i + 1][0] if i + 1 < len(log) else w.t + 1
            if not any(a <= t and end <= b for a, b in windows):
                k = max([j for j, run in enumerate(runs) if run["steps"][0] <= t], default=0)
                w.fail("exchange %d or the pause after it: the device pulls %s outside its reply" % (k, name))

    if len(replies) != len(txns):
        w.fail("transact returned %d times for %d exchanges" % (len(replies), len(txns)))
    for k, (run, reply) in enumerate(zip(runs, replies)):
        if reply != run["result"]:
            w.fail("exchange %d: transact returned %r, it should have returned %r" % (k, reply, run["result"]))
