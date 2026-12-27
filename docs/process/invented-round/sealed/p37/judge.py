"""Test of a RONDEL listener. The peer plays the rotor."""
from wires import Fail

WIRES = {"RIM": "in", "RDY": "out"}
IDLE = {"RIM": 0}
READY = "RDY"
MAX_TICKS = 1_100_000
TAIL = 3000

COUNT = 12
GRACE = 2
GIVE_UP = 200_000
BUSY_MAX = 400
QUIET = 500
LETTERS = ((50, 64, 78), (98, 112, 126), (146, 160, 174))   # A, B, C
BAR = (280, 300, 320)
START = (200, 800, 3000)
HELD_HIGH = (800, 1200, 1600)
NAMES = {1: "BEAT", 2: "STRAIN", 3: "HEAT", 4: "LAST"}
LENGTHS = {1: (2,), 2: (2, 4, 6, 8, 10, 12), 3: (3,), 4: (0,)}
KEYS = ("status", "restarts", "bytes", "kind", "seq", "values")
GOOD = ("BEAT", "STRAIN", "HEAT", "LAST")
CASES = GOOD + ("cut in bar", "cut high", "cut low", "check", "slip", "foreign", "foreign and strange", "strange")


# ---- messages ----
def bits_of(data):
    return [(byte >> i) & 1 for byte in data for i in range(8)]


def check_of(data):
    r = 0xC3A5
    for b in bits_of(data):
        f = (r >> 15) ^ b
        r = (r << 1) & 0xFFFF
        if f:
            r ^= 0x755B
    return r


assert check_of([0x85, 0x90]) == 0x3247     # the example on the sheet


def signed(lo, hi):
    v = lo | hi << 8
    return v - 65536 if v & 0x8000 else v


def message(rng, rotor, kind, n):
    """Returns (bits in sending order, sequence number, body)."""
    seq = rng.randrange(16)
    body = [rng.randrange(256) for _ in range(n)]
    data = [rotor | kind << 5, n | seq << 4] + body
    c = check_of(data)
    return bits_of(data) + [(c >> i) & 1 for i in range(15, -1, -1)], seq, body


def known(rng, rotor, kind=None):
    if kind is None:
        kind = rng.choice((1, 2, 3))
    n = rng.choice(LENGTHS[kind])
    return (kind,) + message(rng, rotor, kind, n)


def decoded(kind, body):
    if kind == 3:
        return [body[0], signed(body[1], body[2])]
    if kind == 1:
        return [body[0] | body[1] << 8]
    return [signed(body[i], body[i + 1]) for i in range(0, len(body), 2)]


def intervals(bits, slip=None):
    """Bar and bits as (min, nominal, max). Bit number ``slip`` repeats the letter before it."""
    out, letter = [BAR], 1
    for i, b in enumerate(bits):
        if i != slip:
            letter = (letter + (2 if b else 1)) % 3
        out.append(LETTERS[letter])
    return out


def result(status, restarts, count, kind=None, seq=None, values=None):
    return dict(zip(KEYS, (status, restarts, count, kind, seq, values)))


def given_up(rng, rotor, restarts):
    """Intervals of messages that are given up, each by a restart, while the line is high."""
    out = []
    for _ in range(restarts):
        _, bits, _, _ = known(rng, rotor)
        out += intervals(bits[:rng.randrange(1, 40, 2)])
    return out


def strange_form(rng):
    """Kind and n of a strange message. Half of them have no body, most of these are STRAIN."""
    if rng.random() < 0.5:
        return rng.choice((2, 2, 2, rng.choice((0, 1, 3, 5, 6, 7)))), 0
    kind, n = rng.choice(((0, None), (5, None), (6, None), (7, None),
                          (1, 3), (2, 5), (2, 14), (3, 2), (4, 1)))
    return kind, rng.randrange(1, 16) if n is None else n


def plan(rng, rotor, case, restarted):
    """Returns (intervals after the first rising edge, expected return value).

    ``restarted``: the good message that follows after restarts in this run."""
    if case in GOOD:
        restarts = rng.choice((1, 2, 3)) if case == restarted else 0
        script = given_up(rng, rotor, restarts)
        kind = {v: k for k, v in NAMES.items()}[case]
        _, bits, seq, body = known(rng, rotor, kind)
        return script + intervals(bits), result("ok", restarts, len(bits) // 8, case, seq, decoded(kind, body))

    if case == "cut in bar":
        return [], result("cut", 0, 0)

    if case == "cut high":                              # the line is high after an odd number of bits
        _, bits, _, _ = known(rng, rotor)
        j = rng.randrange(1, len(bits), 2)
        return intervals(bits[:j]), result("cut", 0, j // 8)

    if case == "cut low":                               # with one restart before it
        _, first, _, _ = known(rng, rotor)
        _, bits, _, _ = known(rng, rotor)
        i = rng.randrange(9, len(first), 2)
        j = rng.randrange(0, len(bits), 2)
        return intervals(first[:i]) + intervals(bits[:j]), result("cut", 1, j // 8)

    # At least one restart in four of these cases, so that every run shows a lost count with each status.
    restarts = rng.choice((0, 1, 2, 3) if case == "foreign and strange" else (1, 2, 3))
    script = given_up(rng, rotor, restarts)

    if case == "check":                                 # one wrong bit, or two neighbours; never in n
        _, bits, _, _ = known(rng, rotor)
        wide = rng.choice((1, 2))
        places = [p for p in range(len(bits) - wide + 1) if p + wide <= 8 or p >= 12]
        p = rng.choice(places)
        for i in range(p, p + wide):
            bits[i] ^= 1
        return script + intervals(bits), result("check", restarts, len(bits) // 8)

    if case == "slip":
        _, bits, _, _ = known(rng, rotor)
        i = rng.randrange(len(bits))
        return script + intervals(bits, i), result("slip", restarts, i // 8)

    other = (rotor + rng.randrange(1, 32)) % 32
    if case == "foreign":
        _, bits, _, _ = known(rng, other)
        return script + intervals(bits), result("foreign", restarts, len(bits) // 8)

    kind, n = strange_form(rng)
    if case == "foreign and strange":                   # "foreign" comes first
        bits, _, _ = message(rng, other, kind, n)
        return script + intervals(bits), result("foreign", restarts, len(bits) // 8)

    assert case == "strange"
    bits, seq, body = message(rng, rotor, kind, n)
    return script + intervals(bits), result("strange", restarts, len(bits) // 8, None, seq, body)


# ---- the run ----
def transactions(rng):
    return [{"rotor": r} for r in rng.sample(range(32), COUNT)]


def rotor_unit(w, txns):
    cases = list(CASES)
    w.rng.shuffle(cases)
    last = w.rng.choice(GOOD)                           # a message must get through after every fault
    cases.remove(last)
    cases.append(last)
    restarted = w.rng.choice(GOOD)
    plans = [plan(w.rng, t["rotor"], c, restarted) for t, c in zip(txns, cases)]
    w.log["expected"] = [p[1] for p in plans]
    w.log["started"] = w.log["ended"] = 0

    def still_open(k):
        if w.done >= k:
            w.fail("exchange %d: transact returned before the exchange was over "
                   "(RIM must have been low for %d ticks)" % (k, QUIET))

    for k, (script, _) in enumerate(plans):
        yield from w.begun(k)
        yield from w.sleep(w.span(*START) - 1)          # the edge is on the wire one tick after drive()
        still_open(k)
        level = 1
        w.drive("RIM", 1)
        w.log["started"] = k + 1
        for limits in script:
            yield from w.sleep(w.span(*limits))
            still_open(k)
            level ^= 1
            w.drive("RIM", level)
        if level:                                       # stopped while high
            yield from w.sleep(w.span(*HELD_HIGH))
            still_open(k)
            w.drive("RIM", 0)
        yield from w.sleep(QUIET + 1 - GRACE)           # the edge is on the wire one tick after drive()
        still_open(k)
        w.log["ended"] = k + 1


def ready_watch(w, txns):
    if w.level("RDY"):
        w.fail("before exchange 0: RDY must be low after the setup")
    for k in range(len(txns) + 1):                      # the last round only sees that RDY stays low
        while w.txn < k:
            yield ("c", ("*", "RDY"), None)
            if w.txn < k and w.level("RDY"):
                if k == len(txns):
                    w.fail("after exchange %d: RDY must stay low after the last exchange, "
                           "but it went high before transact was called again" % (k - 1))
                w.fail("exchange %d: RDY went high before transact was called for it" % k)
        if (yield from w.wait("RDY", 1, GIVE_UP)) is None:
            w.fail("exchange %d: RDY did not go high within %d ticks of the call of transact" % (k, GIVE_UP))
        yield from w.change(("RDY", "RIM"))
        if not w.level("RIM"):
            w.fail("exchange %d: RDY went low before the first rising edge of RIM" % k)
        if (yield from w.wait("RDY", 0, BUSY_MAX + GRACE)) is None:
            w.fail("exchange %d: RDY must be low at most %d ticks after the first rising edge of RIM" % (k, BUSY_MAX))


def peers(w, txns):
    return [rotor_unit(w, txns), ready_watch(w, txns)]


def same(a, b):
    if type(a) is not type(b):
        return False
    if isinstance(a, list):
        return len(a) == len(b) and all(type(x) is int and x == y for x, y in zip(a, b))
    return a == b


def check(w, txns, replies):
    for k, want in enumerate(w.log["expected"]):
        if w.log["started"] <= k:
            raise Fail("exchange %d: RDY never went high long enough for the rotor to send, "
                       "but transact returned" % k)
        if w.log["ended"] <= k:
            raise Fail("exchange %d: transact returned before the exchange was over" % k)
        got = replies[k] if k < len(replies) else None
        if not isinstance(got, dict):
            raise Fail("exchange %d: transact must return a dict, but it returned %r" % (k, got))
        if set(got) != set(KEYS):
            raise Fail("exchange %d: the returned dict must have exactly the keys %s" % (k, ", ".join(KEYS)))
        for key in KEYS:
            if not same(got[key], want[key]):
                raise Fail("exchange %d (sent: %s): returned %s must be %r, but it is %r"
                           % (k, want["status"], key, want[key], got[key]))
