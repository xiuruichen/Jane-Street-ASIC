"""A correct LARDER cartridge, with planted faults."""

FAULTS = {
    "check_not_complemented": "reply check",
    "check_not_chained": "reply check",
    "late_reply": "the limit is 480",
    "slow_echo": "the limit is 240",
    "short_settle": "stable for only",
    "digit_not_held": "changed before the next STEP",
    "value_msb_first": "the reply has verdict",
    "reserve_ignored": "the reply has verdict",
    "zero_refused": "the reply has verdict",
    "returns_early": "transact returned before the farewell",
    "tell_answered":"a TELL must not be answered",
    "last_left_out": "never took place",
    "wrong_return": "transact returned",
    "ready_stays_high": "READY fell",
}

KINDS = ("LOOK", "DRAW", "TELL")
LEVELS = {0: (0, 1), 1: (1, 0), 2: (0, 0), None: (1, 1)}
DIGIT = {v: k for k, v in LEVELS.items()}


def digits(value, count):
    return [value // 3 ** i % 3 for i in range(count)]


def run_sum(s, ds):
    for x in ds:
        s = (2 * s + x + 1) % 27
    return s


def put(d, digit):
    for name, level in zip("AB", LEVELS[digit]):
        if level:
            d.release(name)
        else:
            d.drive(name, 0)


def decide(kind, slot, number, txn, fault):
    if kind == 2:
        return None, None
    have = txn["stock"][slot]
    if kind == 0:
        return (0 if have > number else 1 if have == number else 2), have
    free = have if fault == "reserve_ignored" else max(0, have - txn["reserve"])
    if fault == "zero_refused" and free == 0:
        return 2, 0
    if number <= free:
        return 0, number
    return (1, free) if free else (2, 0)


def setup(d):
    d.drive("ECHO", 0)
    d.drive("READY", 0)
    d.release("A")
    d.release("B")


def reply_step(d, n, x):
    """Step n from 11 on: puts digit x (None: blank) on the wires and acknowledges."""
    yield from d.wait("STEP", n % 2)
    if n == 11:
        yield from d.sleep(700 if d.fault == "late_reply" else d.span(6, 160, 400))
    else:
        yield from d.sleep(d.span(6, 20, 160))
    put(d, x)
    yield from d.sleep(10 if d.fault == "short_settle" else d.span(32, 40, 60))
    d.drive("ECHO", n % 2)
    if d.fault == "digit_not_held":
        yield from d.sleep(10)
        put(d, None)


def transact(d, txn, k):
    if d.fault == "last_left_out" and k == 10:
        yield from d.sleep(5000)
        return {"kind": "TELL", "slot": 0, "number": 0, "verdict": None, "value": None}

    yield from d.sleep(d.span(800, 1500, 4000))     # the values arrive over the slow link
    d.drive("READY", 1)

    got = []
    for n in range(1, 11):
        yield from d.wait("STEP", n % 2)
        got.append(DIGIT[d.level("A"), d.level("B")] or 0)
        if n == 1 and d.fault != "ready_stays_high":
            d.drive("READY", 0)
        yield from d.sleep(320 if d.fault == "slow_echo" and n == 5 else d.span(6, 60, 220))
        d.drive("ECHO", n % 2)

    kind, slot = got[0], got[1]
    number = sum(x * 3 ** i for i, x in enumerate(got[2:7]))
    verdict, value = decide(kind, slot, number, txn, d.fault)

    if kind != 2:
        shown = digits(value, 5)
        if d.fault == "value_msb_first":
            shown.reverse()
        body = [verdict] + shown
        s = run_sum(7 if d.fault == "check_not_chained" else run_sum(7, got[:7]), body)
        send = body + digits(s if d.fault == "check_not_complemented" else 26 - s, 3)
    elif d.fault == "tell_answered":
        send = [0]
    else:
        send = [None]

    for n, x in enumerate(send, 11):
        yield from reply_step(d, n, x)
    farewell = reply_step(d, 11 + len(send), None)
    if d.fault == "returns_early":
        d.spawn(farewell)
    else:
        yield from farewell
        yield from d.sleep(20)
    d.drive("READY", 0)
    result = {"kind": KINDS[kind], "slot": slot, "number": number, "verdict": verdict, "value": value}
    if d.fault == "wrong_return":
        result["number"] = (number + 1) % 243
    return result
