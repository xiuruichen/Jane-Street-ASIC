"""Test of a Larder Link device. The peer here is the ingredient cassette. The rules are in sheet.md."""
from wires import Fail  # noqa: F401  (raised through w.fail)

WIRES = {"BAY": "out", "UP": "out", "DOWN": "in"}
IDLE = {"DOWN": 0}
READY = None
MAX_TICKS = 1_200_000
TAIL = 3000

GRACE = 2
GIVE_UP = 120_000
LENGTHS = ((40, 48, 56), (72, 80, 88), (104, 112, 120))     # short, mid, long
TAIL_PULSE = (152, 160, 168)
START = (100, 200, 300)
ANSWER = (200, 500, 1500)
REACT = (20, 80, 140)
FINISH = (100, 200, 300)
FENCE = 8
FROM_DEVICE, FROM_PEER = (5, 2, 7), (3, 6, 1)


def octal(value, n):
    """n octal digits, most significant first."""
    return [(value >> (3 * i)) & 7 for i in range(n - 1, -1, -1)]


def check_digits(digits, start):
    a, b, c = start
    for d in digits:
        a_new = (b + 3 * d + 1) % 8
        b_new = c ^ a_new
        c_new = (a + b_new) % 8
        a, b, c = a_new, b_new, c_new
    return [a, b, c]


# the worked examples of the sheet
assert check_digits([1, 2, 3, 4, 5, 4, 4], FROM_DEVICE) == [1, 0, 5]
assert check_digits([4, 2, 2], FROM_PEER) == [3, 4, 5]
assert check_digits([2, 2, 2, 7, 6, 4, 2, 0, 1], FROM_DEVICE) == [6, 0, 4]
assert check_digits([5, 1, 1, 5], FROM_PEER) == [2, 7, 4]
assert check_digits([3, 5, 4, 1], FROM_DEVICE) == [3, 1, 1]
assert check_digits([6, 4, 5, 3], FROM_PEER) == [3, 5, 3]


def transactions(rng):
    sizes = [4, 4, 5, 6, 6, 7, 8, 8]
    rng.shuffle(sizes)
    return [{"slot": rng.randint(0, 63),
             "edition": rng.randint(0, 511),
             "portions": [rng.randint(0, 511) for _ in range(n)]} for n in sizes]


def make_plan(rng, txns):
    """What the cassette will answer: per exchange the list of (offset, count) and the final value."""
    pulls = [0, 0, 1, 1, 2, 2, 3, 4]                        # 0: HELD, otherwise the number of PULLs before KEEP
    rng.shuffle(pulls)
    counts = [1, 1, 1, 2, 2, 2, 3, 3, 3, 4, 4, 4, 4]        # one for each PULL of the run
    rng.shuffle(counts)
    plan = []
    for txn, n in zip(txns, pulls):
        wanted = []
        for _ in range(n):
            count = counts.pop()
            wanted.append((rng.randint(0, len(txn["portions"]) - count), count))
        plan.append({"pulls": wanted, "held": n == 0, "value": rng.randint(0, 511)})
    return plan


# ---- frames ----
def send(w, body):
    """Send one frame on DOWN. Returns the tick of its last edge."""
    for value in [FENCE] + body + check_digits(body, FROM_PEER):
        w.drive("DOWN", 1)
        yield from w.sleep(w.span(*LENGTHS[value // 3]))
        w.drive("DOWN", 0)
        yield from w.sleep(w.span(*LENGTHS[value % 3]))
    w.drive("DOWN", 1)
    yield from w.sleep(w.span(*TAIL_PULSE))
    w.drive("DOWN", 0)
    return w.t + 1                                          # visible from the next tick on


def weight(length):
    for i, (lo, _, hi) in enumerate(LENGTHS):
        if lo - GRACE <= length <= hi + GRACE:
            return i
    return None


def hear(w, k, name, fields):
    """Receive one frame on UP, whose first edge is now, and compare it. Returns the tick of its last edge."""
    who = "exchange %d: %s" % (k, name)
    values, rise = [], w.t
    while True:
        fall = yield from w.edge("UP", "fall", 400)
        if fall is None:
            w.fail("%s: UP stays high for more than 400 ticks inside the frame" % who)
        high = fall - rise
        if TAIL_PULSE[0] - GRACE <= high <= TAIL_PULSE[2] + GRACE:
            break
        h = weight(high)
        if h is None:
            w.fail("%s: a high level of %d ticks on UP is not a legal length" % (who, high))
        rise = yield from w.edge("UP", "rise", 400)
        if rise is None:
            w.fail("%s: UP stays low for more than 400 ticks inside the frame, before any tail" % who)
        low = weight(rise - fall)
        if low is None:
            w.fail("%s: a low level of %d ticks on UP is not a legal length" % (who, rise - fall))
        value = 3 * h + low
        if not values and value != FENCE:
            w.fail("%s: the frame does not start with a fence" % who)
        if values and value == FENCE:
            w.fail("%s: there is a fence inside the frame" % who)
        values.append(value)
        if len(values) > 40:
            w.fail("%s: the frame does not end" % who)
    if not values:
        w.fail("%s: the frame does not start with a fence" % who)
    got = values[1:]
    body = [d for _, digits in fields for d in digits]
    if got and got[0] != body[0]:
        w.fail("%s was due, but the frame has kind %d instead of %d" % (who, got[0], body[0]))
    if len(got) != len(body) + 3:
        w.fail("%s has %d digits after the fence instead of %d" % (who, len(got), len(body) + 3))
    at = 0
    for field, digits in fields:
        part = got[at:at + len(digits)]
        if part != digits:
            w.fail("%s has %s with digits %s instead of %s" % (who, field, part, digits))
        at += len(digits)
    want = check_digits(body, FROM_DEVICE)
    if got[at:] != want:
        w.fail("%s has check digits %s instead of %s" % (who, got[at:], want))
    return fall


# ---- the cassette ----
def quiet(w, k, since, what):
    """Neither UP nor BAY may have moved after tick ``since``."""
    if w.edges("BAY", since + 1):
        w.fail("exchange %d: BAY did not stay high %s" % (k, what))
    if w.edges("UP", since + 1):
        w.fail("exchange %d: UP did not stay low %s" % (k, what))


def await_frame(w, k, name, ref, limits, after):
    """Wait for the first edge of a device frame, due inside ``limits`` after tick ``ref``."""
    lo, _, hi = limits
    moved = yield from w.change(("UP", "BAY"), ref + hi + GRACE - w.t)
    if moved is None:
        w.fail("exchange %d: %s did not begin within %d ticks after %s" % (k, name, hi, after))
    if moved == "BAY":
        w.fail("exchange %d: BAY fell after %s, although %s was due" % (k, after, name))
    if w.t - ref < lo - GRACE:
        w.fail("exchange %d: %s began %d ticks after %s, earlier than %d ticks" % (k, name, w.t - ref, after, lo))


def await_end(w, k, ref, limits, after, extra):
    """Wait for the fall of BAY, due inside ``limits`` after tick ``ref``. transact may not return before it.

    Nothing wakes a peer when transact returns, so w.done is looked at on every tick while BAY is still high.
    A device that drives BAY low and returns in the same tick is first seen as done when BAY is already low.
    """
    lo, _, hi = limits
    moved, returned = None, None
    while moved is None and w.t < ref + hi + GRACE:
        if returned is None and w.done >= k:
            returned = w.t
        moved = yield from w.change(("BAY", "UP"), 1)
    if returned is not None and w.t - returned > GRACE:
        w.fail("exchange %d: transact returned before BAY fell" % k)
    if moved is None:
        w.fail("exchange %d: BAY did not fall within %d ticks after %s" % (k, hi, after))
    if moved == "UP":
        w.fail("exchange %d: UP moved after %s, %s" % (k, after, extra))
    if w.t - ref < lo - GRACE:
        w.fail("exchange %d: BAY fell %d ticks after %s, earlier than %d ticks" % (k, w.t - ref, after, lo))


def cassette(w, txns):
    plan, over = w.log["plan"], -1
    for k, txn in enumerate(txns):
        yield from w.begun(k)
        if w.edges("BAY", over + 1, w.t):
            w.fail("exchange %d: BAY moved before transact was called" % k)
        if (yield from w.wait("BAY", 1, GIVE_UP)) is None:
            w.fail("exchange %d: BAY did not rise within %d ticks after the call of transact" % (k, GIVE_UP))
        bay = w.t
        if w.edges("UP", over + 1, bay + 1):
            w.fail("exchange %d: UP moved while BAY was low" % k)

        yield from await_frame(w, k, "ASK", bay, START, "the rise of BAY")
        end = yield from hear(w, k, "ASK", [
            ("kind", [1]), ("slot", octal(txn["slot"], 2)), ("edition", octal(txn["edition"], 3)),
            ("top", [len(txn["portions"]) - 1])])
        if w.edges("BAY", bay + 1):
            w.fail("exchange %d: BAY did not stay high during ASK" % k)

        for offset, count in plan[k]["pulls"]:
            yield from w.until(end + w.span(*ANSWER) - 1)
            last = yield from send(w, [4, offset, count])
            quiet(w, k, end, "between a device frame and the end of PULL")
            yield from await_frame(w, k, "GIVE", last, REACT, "the last edge of PULL")
            end = yield from hear(w, k, "GIVE", [("kind", [2]), ("offset", [offset]), ("count", [count])] + [
                ("portion %d" % i, octal(txn["portions"][i], 3)) for i in range(offset, offset + count)])
            if w.edges("BAY", bay + 1):
                w.fail("exchange %d: BAY did not stay high during GIVE" % k)

        value = plan[k]["value"]
        yield from w.until(end + w.span(*ANSWER) - 1)
        if plan[k]["held"]:
            last = yield from send(w, [6] + octal(value, 3))
            quiet(w, k, end, "between ASK and the end of HELD")
            yield from await_end(w, k, last, REACT, "the last edge of HELD", "but HELD must not be answered")
        else:
            last = yield from send(w, [5] + octal(value, 3))
            quiet(w, k, end, "between GIVE and the end of KEEP")
            yield from await_frame(w, k, "SEAL", last, REACT, "the last edge of KEEP")
            end = yield from hear(w, k, "SEAL", [("kind", [3]), ("seal", octal(value ^ txn["edition"], 3))])
            if w.edges("BAY", bay + 1):
                w.fail("exchange %d: BAY did not stay high during SEAL" % k)
            yield from await_end(w, k, end, FINISH, "the last edge of SEAL", "but nothing may follow SEAL")
        over = w.t
        w.log["over"].append(over)


def peers(w, txns):
    w.log["plan"] = make_plan(w.rng, txns)
    w.log["over"] = []
    return [cassette(w, txns)]


def same(got, want):
    """Equal in value and in type."""
    if type(got) is not type(want):
        return False
    if isinstance(want, dict):
        return set(got) == set(want) and all(same(got[key], want[key]) for key in want)
    if isinstance(want, list):
        return len(got) == len(want) and all(same(x, y) for x, y in zip(got, want))
    return got == want


def check(w, txns, replies):
    for name in ("BAY", "UP"):
        if w.trace[name][0][1] != 0:
            w.fail("before exchange 0: %s is not at its idle level 0 after the setup" % name)
    over = w.log["over"]
    if len(over) < len(txns):
        w.fail("exchange %d: it was not carried out completely on the wires" % len(over))
    for name in ("BAY", "UP"):
        if w.edges(name, over[-1] + 1):
            w.fail("exchange %d: %s moved after the end of the last exchange" % (len(txns) - 1, name))
    if len(replies) != len(txns):
        w.fail("exchange %d: transact gave no result" % len(replies))
    for k, plan in enumerate(w.log["plan"]):
        want = {"outcome": "held" if plan["held"] else "kept", "value": plan["value"],
                "pulls": [8 * offset + count for offset, count in plan["pulls"]]}
        if not same(replies[k], want):
            w.fail("exchange %d: transact returned %r instead of %r" % (k, replies[k], want))
