"""Test of the Tricklet link. The peer is the reagent cartridge."""
from wires import Fail  # noqa: F401  (raised through w.fail)

WIRES = {"L": "out", "A": "bidir0", "B": "bidir0", "C": "bidir0"}
IDLE = {}
READY = None
MAX_TICKS = 1_200_000       # room for a wait of GIVE_UP before each of the 10 exchanges
TAIL = 3000

ABC = ("A", "B", "C")
GRACE = 2
GIVE_UP = 100_000
SKEW = 4
SETTLE = 10

ASK, OFFER, BUSY, TAKE, LEAVE, AGAIN = 0x6, 0x5, 0x9, 0xC, 0x3, 0xA
NAMES = {ASK: "ASK", TAKE: "TAKE", LEAVE: "LEAVE", AGAIN: "AGAIN"}

# case -> the peer's answers in turn: (contents, damage), or None for silence
PLAN = {
    "full": [("full", None)],
    "low": [("low", None)],
    "busy": [("busy", None)],
    "silent": [None],
    "other tag": [("other tag", None)],
    "busy other tag": [("busy other tag", None)],
    "mended": [("part", "pair"), ("exact", None)],
    "mended other kind": [("part", "step"), ("other kind", None)],
    "twice": [("part", "pair"), ("part", "pair")],
    "lost": [("part", "pair"), None],
}


# ---- coding ----
def crc(data):
    r = 0x7E19
    for b in data:
        r ^= b
        for _ in range(8):
            r = (r >> 1) ^ 0xB2D5 if r & 1 else r >> 1
    return r


def with_check(body):
    c = crc(body)
    return list(body) + [c & 255, c >> 8]


def pairs_of(data):
    return [(b >> s) & 3 for b in data for s in (0, 2, 4, 6)]


def base(i):
    return 4 if i % 2 else 1


def states_of(pairs, head, illegal_from=None):
    """All states of a message. illegal_from: make the first suitable data step from this one on (cyclic) illegal."""
    steps = [base(i) + v for i, v in enumerate(pairs)]
    if illegal_from is not None:
        n = len(steps)
        for j in range(n):
            i = (illegal_from + j) % n
            if (steps[i] + 4) % 8:
                steps[i] = (steps[i] + 4) % 8
                break
    out = list(head)
    for s in steps:
        out.append((out[-1] + s) % 8)
    out.append(5 if out[-1] == 7 else 7)
    out.append(0)
    return out


def _self_test():
    """The worked exchange of the sheet."""
    for body, head, data in (
        ([0x67, 0x12, 0xDC, 0x05], (5, 2), "636362401021301562301574"),
        ([0x57, 0xB0, 0x04, 0x2A, 0x3F], (2, 5), "1605626452372037326253760463"),
        ([0xC7, 0xB0, 0x04], (5, 2), "63434042301563634374"),
    ):
        full = with_check(body)
        got = "".join(map(str, states_of(pairs_of(full), head)[2:-2]))
        assert got == data, "sheet example differs: bytes %s, states %s" % (bytes(full).hex(" "), got)


_self_test()


# ---- what the user asks for ----
def transactions(rng):
    txns = []
    for _ in range(len(PLAN)):
        want = rng.randint(600, 65000)
        txns.append({"tag": rng.randint(0, 15), "well": rng.randint(0, 255), "want": want,
                     "least": rng.randint(300, want - 200)})
    return txns


# ---- the peer ----
def state(w):
    return w.level("A") + 2 * w.level("B") + 4 * w.level("C")


def next_step(w, k, name, ref, lo, hi, since):
    """Waits for one step of the device. Returns the tick of its first edge, of its last edge, and the state."""
    if w.level("L") == 0:
        w.fail(f"exchange {k}: L fell before {name} was complete")
    got = yield from w.change(ABC + ("L",), max(1, ref + hi + GRACE - w.t))
    if w.level("L") == 0:
        w.fail(f"exchange {k}: L fell before {name} was complete")
    if got is None:
        w.fail(f"exchange {k}: {name}: the next step did not come within {hi} ticks after {since}")
    t = w.t
    if t < ref + lo - GRACE:
        w.fail(f"exchange {k}: {name}: a step came {t - ref} ticks after {since}, sooner than {lo} ticks")
    yield from w.until(t + SETTLE)
    last = t
    for n in ABC:
        e = w.edges(n, t, t + SETTLE + 1)
        if len(e) > 1:
            w.fail(f"exchange {k}: {name}: wire {n} changed more than once in one step")
        if e:
            last = max(last, e[0][0])
    if last > t + SKEW + GRACE:
        w.fail(f"exchange {k}: {name}: the wires of one step changed more than {SKEW} ticks apart")
    return t, last, state(w)


def hear(w, k, body, ref, lo, hi, since, free_from):
    """Receives the message that is due from the device and returns the tick of its last edge."""
    name = NAMES[body[0] >> 4]
    due = with_check(body)
    first, last, s = yield from next_step(w, k, name, ref, lo, hi, since)
    t = first
    if s != 5:
        w.fail(f"exchange {k}: {name}: the head must begin with state 5, not {s}")
    prev = "the step before"
    t, last, s = yield from next_step(w, k, name, t, 50, 70, prev)
    if s != 2:
        w.fail(f"exchange {k}: {name}: the second state of the head must be 2, not {s}")
    got = []
    for i in range(4 * len(due)):
        t, last, new = yield from next_step(w, k, name, t, 50, 70, prev)
        v = (new - s) % 8 - base(i)
        if not 0 <= v <= 3:
            w.fail(f"exchange {k}: {name}: data step {i} goes from state {s} to {new}, which is illegal")
        s = new
        if i % 4 == 0:
            got.append(0)
        got[-1] |= v << (2 * (i % 4))
        if i == 3 and got[0] != due[0]:
            w.fail(f"exchange {k}: wrong bytes: byte 0 is 0x{got[0]:02X}, but {name} with byte 0 = 0x{due[0]:02X} is due")
    if got[:-2] != due[:-2]:
        w.fail(f"exchange {k}: wrong bytes: {name} carries {bytes(got[:-2]).hex(' ')} "
               f"but must carry {bytes(due[:-2]).hex(' ')}")
    if got[-2:] != due[-2:]:
        w.fail(f"exchange {k}: {name}: the check field bytes are {bytes(got[-2:]).hex(' ')} "
               f"but must be {bytes(due[-2:]).hex(' ')}")
    for must in (5 if s == 7 else 7, 0):
        t, last, s = yield from next_step(w, k, name, t, 50, 70, prev)
        if s != must:
            w.fail(f"exchange {k}: {name}: the tail must go to state {must}, not {s}")
    w.log["heard"].append((k, name, free_from, first, last))
    return last


def say(w, states, start):
    """Sends a message whose first edge is seen at tick start. Lets go afterwards. Returns the tick of its last edge."""
    old, t, last = 0, start, start
    for i, new in enumerate(states):
        moved = [n for b, n in enumerate(ABC) if (old ^ new) >> b & 1]
        lead = w.rng.choice(moved)
        at = sorted((0 if n == lead else w.span(0, 0, SKEW), n) for n in moved)
        yield from w.until(t - 1)
        if i == 0:
            for n in ABC:
                w.drive(n, 0)
        for off, n in at:
            yield from w.until(t - 1 + off)
            w.drive(n, new >> ABC.index(n) & 1)
        last = t + at[-1][0]
        old = new
        t += w.span(50, 60, 70)
    yield from w.until(last + w.span(10, 20, 30) - 1)
    for n in ABC:
        w.release(n)
    return last


def finish(w, k, ref, lo, hi, since, why):
    """L must fall without a further message. Returns the tick."""
    if w.level("L") == 0:
        w.fail(f"exchange {k}: L fell sooner than {lo} ticks after {since}")
    got = yield from w.change(ABC + ("L",), max(1, ref + hi + GRACE - w.t))
    if got is None:
        w.fail(f"exchange {k}: L is still high {hi} ticks after {since}")
    if w.level("L") == 1:
        w.fail(f"exchange {k}: the device sent something, but {why}")
    if w.t < ref + lo - GRACE:
        w.fail(f"exchange {k}: L fell sooner than {lo} ticks after {since}")
    return w.t


def make_answer(w, txn, what):
    """Returns the body of an answer."""
    r, want, least = w.rng, txn["want"], txn["least"]
    kind, tag = OFFER, txn["tag"]
    if what == "full":
        value = r.randint(want + 1, 65535)
    elif what == "exact":
        value = least
    elif what == "low":
        value = r.randint(0, least - 1)
    elif what in ("busy", "busy other tag"):
        kind, value = BUSY, r.randint(0, 65535)
    else:
        value = r.randint(least + 1, want - 1)
    if what in ("other tag", "busy other tag"):
        tag = (tag + r.randint(1, 15)) % 16
    if what == "other kind":
        kind = r.choice([x for x in range(16) if x not in (OFFER, BUSY)])
    return [kind << 4 | tag, value & 255, value >> 8, r.randint(0, 255), r.randint(0, 100)]


def result(name, tries, amount=None, code=None, stock=None):
    return {"result": name, "amount": amount, "code": code, "stock": stock, "tries": tries}


def cartridge(w, txns):
    cases = list(PLAN)
    w.rng.shuffle(cases)
    w.log.update(cases=cases, heard=[], frames=[], due=[])
    if w.level("L"):
        w.fail("L is not at its idle level 0 after the setup")
    for k, txn in enumerate(txns):
        yield from w.begun(k)
        asked = w.t
        if (yield from w.wait("L", 1, GIVE_UP + GRACE)) is None:
            w.fail(f"exchange {k}: L did not rise within {GIVE_UP} ticks")
        rise = w.edges("L")[-1][0]
        if rise < asked - GRACE:
            w.fail(f"exchange {k}: L rose before the exchange was asked for")
        if state(w):
            w.fail(f"exchange {k}: the first step of ASK came sooner than 60 ticks after L rose")
        tag = txn["tag"]
        end = yield from hear(w, k, [ASK << 4 | tag, txn["well"], txn["want"] & 255, txn["want"] >> 8],
                              rise, 60, 200, "L rose", rise)
        for tries, item in enumerate(PLAN[cases[k]], 1):
            if item is None:
                fall = yield from finish(w, k, end, 800, 1000, "the last edge of a message without an answer",
                                         "after silence nothing may be sent")
                due = result("silent", tries)
                break
            what, damage = item
            body = make_answer(w, txn, what)
            pairs, illegal = pairs_of(with_check(body)), None
            if damage == "pair":
                i = w.rng.randrange(len(pairs))
                pairs[i] = (pairs[i] + w.rng.randint(1, 3)) % 4
            elif damage == "step":
                illegal = w.rng.randrange(len(pairs))
            start = end + w.span(100, 300, 600)
            yield from w.until(start - 1)
            if w.level("L") == 0:
                w.fail(f"exchange {k}: L fell sooner than 800 ticks after the last edge of a message without an answer")
            last = yield from say(w, states_of(pairs, (2, 5), illegal), start)
            if w.level("L") == 0:
                w.fail(f"exchange {k}: L fell before the end of the peer's answer")
            since = "the last edge of the answer"
            if damage and tries == 1:
                end = yield from hear(w, k, [AGAIN << 4 | tag], last, 40, 150, since, last + 40)
                continue
            value = body[1] | body[2] << 8
            if damage:
                due, why = result("damaged", tries), "a second damaged answer must not be answered"
            elif what in ("other tag", "busy other tag", "other kind"):
                due, why = result("stray", tries), "an answer with a foreign tag or kind must not be answered"
            elif what == "busy":
                due, why = result("busy", tries, value, body[3], body[4]), "BUSY must not be answered"
            else:
                if value >= txn["least"]:
                    kind, number = TAKE, min(value, txn["want"])
                    due = result("taken", tries, number, body[3], body[4])
                else:
                    kind, number = LEAVE, txn["least"] - value
                    due = result("declined", tries, value, body[3], body[4])
                last = yield from hear(w, k, [kind << 4 | tag, number & 255, number >> 8], last, 40, 150, since, last + 40)
                since, why = f"the last edge of {NAMES[kind]}", f"nothing may follow {NAMES[kind]}"
            fall = yield from finish(w, k, last, 40, 150, since, why)
            break
        w.log["frames"].append((rise, fall))
        w.log["due"].append(due)


def peers(w, txns):
    return [cartridge(w, txns)]


# ---- after the run ----
def check(w, txns, replies):
    frames, dues = w.log["frames"], w.log["due"]
    if len(dues) < len(txns):
        w.fail(f"exchange {len(dues)} never took place completely on the wires")

    # L
    for k in range(1, len(frames)):
        if frames[k][0] - frames[k - 1][1] < 400 - GRACE:
            w.fail(f"exchange {k}: L was low for less than 400 ticks before it rose")
    if [t for t, _ in w.edges("L")] != [t for f in frames for t in f]:
        w.fail("L changed its level outside the exchanges")

    # who drives A, B, C, and when
    heard = w.log["heard"]
    for n in ABC:
        for k, name, _, _, last in heard:
            if w.edges(n, last + 1, last + 60):
                w.fail(f"exchange {k}: wire {n} changed after the tail of {name}")
        log = w.drives[n] + [(w.t + 1, None)]
        runs, since = [], None
        for t, d in log:
            if d is not None and since is None:
                since = t
            elif d is None and since is not None:
                runs.append((since, t))
                since = None
        for a, b in runs:
            home = [h for h in heard if a <= h[4] and b > h[3]]
            if not home:
                k = max([i for i, f in enumerate(frames) if f[0] <= a], default=0)
                w.fail(f"exchange {k} or the pause after it: the device drives {n} when it has nothing to send")
            k, name, free_from, _, last = home[0]
            if a < free_from - GRACE:
                w.fail(f"exchange {k}: the device drives {n} too early before {name}")
            if b > last + 40 + GRACE:
                w.fail(f"exchange {k}: the device still drives {n} more than 40 ticks after the last edge of {name}")
        for k, name, _, first, last in heard:
            if not any(a <= first + SKEW + GRACE and b >= last + 10 - GRACE for a, b in runs):
                w.fail(f"exchange {k}: the device does not drive {n} from the first step of {name} "
                       f"until 10 ticks after its last edge")

    # what the user got
    if len(replies) != len(txns):
        w.fail(f"transact returned {len(replies)} times for {len(txns)} exchanges")
    for k, (got, due) in enumerate(zip(replies, dues)):
        if not isinstance(got, dict) or set(got) != set(due):
            w.fail(f"exchange {k}: transact returned {got!r}, not a dict with the keys {', '.join(due)}")
        for key, v in due.items():
            if type(got[key]) is not type(v) or got[key] != v:
                w.fail(f"exchange {k}: transact returned {got[key]!r} for {key!r}, but it must be {v!r}")
