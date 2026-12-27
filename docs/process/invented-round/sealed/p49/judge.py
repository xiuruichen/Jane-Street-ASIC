"""Test for a SEPTAL device: plays the logger that sends parcels. See sheet.md."""
from wires import Fail

WIRES = {"ASK": "in", "L0": "in", "L1": "in", "L2": "in", "GOT": "out", "RDY": "out"}
IDLE = {"ASK": 0, "L0": 0, "L1": 0, "L2": 0}
READY = "RDY"
MAX_TICKS = 1_200_000
TAIL = 3000

GRACE = 2
GIVE_UP = 100_000       # ASK change to GOT change
READY_OFF = 400         # first ASK change to RDY fall

HEAD, SERIAL, BODY, SEAL_A, SEAL_B, REST = 1, 2, 3, 4, 5, 7
SAMPLES, NOTE, STAMP = 0, 1, 2
KIND_NAMES = ("SAMPLES", "NOTE", "STAMP")

# kind, destination, seal agrees, REST groups, size (values or characters; None: random)
CASES = (
    (SAMPLES, "own", True, 0, 4),
    (SAMPLES, "all", True, 1, None),
    (SAMPLES, "own", False, 2, 1),
    (NOTE, "own", True, 1, None),
    (NOTE, "all", False, 0, 1),
    (NOTE, "other", True, 0, None),
    (NOTE, "own", True, 2, 10),
    (STAMP, "own", True, 2, None),
    (STAMP, "all", True, 0, None),
    (STAMP, "other", False, 1, None),
)


def seal_of(data):
    r = 0x4C21
    for byte in data:
        for i in range(8):
            t = (r >> 15) ^ ((byte >> i) & 1)
            r = (r << 1) & 0xFFFF
            if t:
                r ^= 0x9A6B
    return r


def postures(groups):
    """The posture of every step of a parcel, given as (mark, byte) pairs."""
    out, p = [], 0
    for mark, byte in groups:
        value = 256 * mark + byte
        for weight in (343, 49, 7, 1):
            p = (p + value // weight % 7 + 1) % 8
            out.append(p)
    return out


# the worked example of the sheet
assert seal_of([0x31]) == 0x5DB3 and seal_of([0x31, 0x07]) == 0x5D7E
assert seal_of([0x31, 0x07, 0x48]) == 0x3BC6 and seal_of([0x31, 0x07, 0x48, 0x69]) == 0x00EC
assert postures([(1, 0x31), (2, 7), (3, 0x48), (7, 0x5A), (3, 0x69), (4, 0), (5, 0xEC)]) == [
    1, 0, 2, 7, 1, 5, 2, 4, 7, 3, 5, 6, 4, 0, 3, 2, 5, 1, 7, 5, 0, 7, 6, 1, 6, 1, 0, 5]


def transactions(rng):
    return [{"bay": b} for b in rng.sample(range(1, 16), len(CASES))]


def make_parcel(rng, own, case):
    """Returns (postures of all steps, what transact must return)."""
    kind, dest, agrees, rests, size = case
    if dest == "own":
        bay = own
    elif dest == "all":
        bay = 0
    else:
        bay = rng.choice([b for b in range(1, 16) if b != own])
    serial = rng.randint(0, 255)
    want = {"kind": KIND_NAMES[kind], "bay": bay, "serial": serial}
    if kind == SAMPLES:
        channel = rng.randint(0, 255)
        values, body = [], [channel]
        for i in range(size or rng.randint(1, 4)):
            high = rng.randint(128, 255) if i == 0 else rng.randint(0, 255)     # one negative value at least
            low = rng.choice([b for b in range(256) if b != high])
            body += [high, low]
            word = 256 * high + low
            values.append(word - 65536 if word >= 32768 else word)
        want["channel"], want["values"] = channel, values
    elif kind == NOTE:
        body = [rng.randint(32, 126) for _ in range(size or rng.randint(2, 9))]
        want["text"] = "".join(chr(b) for b in body)
    else:
        body = [rng.randint(0, 255) for _ in range(4)] + [rng.randint(0, 199)]
        want["seconds"] = (body[0] << 24) | (body[1] << 16) | (body[2] << 8) | body[3]
        want["parts"] = body[4]
    head = 16 * bay + kind
    calc = seal_of([head, serial] + body)
    seal = calc if agrees else calc ^ rng.randint(1, 0xFFFF)
    want["seal"], want["calc"] = seal, calc
    middle = [(BODY, b) for b in body]
    for _ in range(rests):
        middle.insert(rng.randint(0, len(middle)), (REST, rng.randint(0, 255)))
    groups = [(HEAD, head), (SERIAL, serial)] + middle + [(SEAL_A, seal >> 8), (SEAL_B, seal & 255)]
    return postures(groups), (None if dest == "other" else want)


def peers(w, txns):
    cases = list(CASES)
    w.rng.shuffle(cases)
    w.log["parcels"] = [make_parcel(w.rng, txn["bay"], case) for txn, case in zip(txns, cases)]
    # Three long pauses in every run, each in another parcel: before the first step, inside a group while ASK is 1,
    # and between two groups. Each is (exchange, index of the step that comes after the pause).
    a, b, c = w.rng.sample(range(len(txns)), 3)
    steps = [len(p[0]) for p in w.log["parcels"]]
    w.log["pauses"] = {(a, 0), (b, w.rng.randrange(1, steps[b], 2)), (c, w.rng.randrange(4, steps[c], 4))}
    w.log["begin"] = []       # tick at which transact was called for exchange k
    w.log["taken"] = 0          # parcels that were sent and acknowledged completely
    return [calls(w, len(txns)), logger(w)]


def calls(w, n):
    for k in range(n):
        while w.txn < k:
            yield from w.change(("*",))
        w.log["begin"].append(w.t)


def put(w, posture):
    for i in range(3):
        w.drive("L%d" % i, (posture >> i) & 1)


def logger(w):
    for k, (steps, _) in enumerate(w.log["parcels"]):
        yield from w.begun(k)
        if w.done >= k or w.txn > k:
            w.fail("exchange %d: the parcel was not taken, transact returned without raising RDY for it" % k)
        first, ask = None, 0
        for i, posture in enumerate(steps):
            if (k, i) in w.log["pauses"]:
                rest = w.span(30_000, 40_000, 50_000)
            elif i == 0:
                rest = w.span(100, 400, 2000)
            else:
                rest = w.span(24, 60, 200)
            yield from w.sleep(rest - 1)
            put(w, posture)
            yield from w.sleep(w.span(24, 30, 60))
            if w.done >= k or w.txn > k:
                w.fail("exchange %d: transact returned before the parcel was over" % k)
            if w.level("GOT") != ask:
                w.fail("exchange %d: GOT changed without a request on ASK" % k)
            if first is None:
                if not w.level("RDY"):
                    w.fail("exchange %d: RDY fell before the first change of ASK" % k)
                first = w.t + 1
            ask ^= 1
            w.drive("ASK", ask)
            t = yield from w.edge("GOT", "any", GIVE_UP + GRACE + 1)
            if t is None:
                w.fail("exchange %d: GOT did not follow ASK within %d ticks" % (k, GIVE_UP))
            if w.level("RDY") and t > first + READY_OFF + GRACE:
                w.fail("exchange %d: RDY was not low %d ticks after the first change of ASK" % (k, READY_OFF))
        w.log["taken"] = k + 1
        yield from w.sleep(w.span(24, 60, 200) - 1)
        put(w, 0)


def check_got(w):
    asks, gots, begin = w.edges("ASK"), w.edges("GOT"), w.log["begin"]
    if w.trace["GOT"][0][1] != 0:
        raise Fail("exchange 0: GOT was not at its idle level 0 after the setup")
    for j, (t, _) in enumerate(gots):
        if j >= len(asks) or t <= asks[j][0]:
            k = max(0, sum(b <= t for b in begin) - 1)
            raise Fail("exchange %d: GOT changed without a request on ASK (during or after this exchange)" % k)


def check_ready(w, n):
    asks, begin = w.edges("ASK"), w.log["begin"]
    if w.trace["RDY"][0][1] != 0:
        raise Fail("exchange 0: RDY was not at its idle level 0 after the setup")
    edges, step = w.edges("RDY"), 0
    for k in range(n):
        first = asks[step][0]
        step += len(w.log["parcels"][k][0])
        if len(edges) < 2 * k + 2:
            raise Fail("exchange %d: RDY did not rise and fall once" % k)
        rise, fall = edges[2 * k][0], edges[2 * k + 1][0]
        if rise < begin[k] - GRACE:
            raise Fail("exchange %d: RDY rose before transact was called for this exchange" % k)
        if rise > first:
            raise Fail("exchange %d: RDY was not high until the first change of ASK" % k)
        if fall <= first:
            raise Fail("exchange %d: RDY fell before the first change of ASK" % k)
        if fall > first + READY_OFF + GRACE:
            raise Fail("exchange %d: RDY fell %d ticks after the first change of ASK, at most %d are allowed"
                       % (k, fall - first, READY_OFF))
    if len(edges) > 2 * n:
        raise Fail("exchange %d: RDY changed again after the last exchange" % (n - 1))


def same(got, want):
    if isinstance(want, list):
        return isinstance(got, list) and len(got) == len(want) and all(same(g, x) for g, x in zip(got, want))
    return type(got) is type(want) and got == want


def check_reply(k, got, want):
    if want is None:
        if got is not None:
            raise Fail("exchange %d: the parcel was for another bay, transact must return None" % k)
        return
    if not isinstance(got, dict):
        raise Fail("exchange %d: transact returned %.40r, but the parcel was for this bay and a dict is due" % (k, got))
    for key, value in want.items():
        if key not in got:
            raise Fail("exchange %d: the key '%s' is missing in the returned dict" % (k, key))
        if not same(got[key], value):
            raise Fail("exchange %d: wrong '%s' returned for a %s parcel: %.80r instead of %r"
                       % (k, key, want["kind"], got[key], value))
    if len(got) != len(want):
        raise Fail("exchange %d: the returned dict has keys that do not belong to a %s parcel" % (k, want["kind"]))


def check(w, txns, replies):
    n = len(txns)
    if w.log["taken"] < n:
        raise Fail("exchange %d: the parcel was not taken, transact returned before the parcel was over" % w.log["taken"])
    check_got(w)
    check_ready(w, n)
    if len(replies) != n:
        raise Fail("exchange %d: there is no returned value" % min(len(replies), n - 1))
    for k in range(n):
        check_reply(k, replies[k], w.log["parcels"][k][1])
