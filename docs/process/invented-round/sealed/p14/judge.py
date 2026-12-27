"""Test of a SPINDLE cartridge. The peer plays the station. See sheet.md for the rules."""

WIRES = {"LINE": "od", "RDY": "out"}
IDLE = {}
READY = "RDY"
MAX_TICKS = 900_000
TAIL = 3000

N = 10
GRACE = 2
TOL = 8
OPEN, CLOSE = 300, 200
LENGTHS = (60, 100, 140)            # S, M, L
NAMES = ("S", "M", "L")
RDY_MAX = 400
REPLY_MIN, REPLY_MAX = 120, 480
WHO, TAKE, PEEK, TELL = range(4)
KIND = ("WHO", "TAKE", "PEEK", "TELL")


# ---- coding and check ----
def rotl(v, n):
    return ((v << n) | (v >> (8 - n))) & 255


def seal(data, start=(0x5A, 0xC3)):
    p, q = start
    for b in data:
        p = rotl((p + b) & 255, 3)
        q = rotl(q ^ p, 1)
    return [p, q]


def steps(data):
    """Indices into LENGTHS of the bit intervals of a message."""
    out, at = [], 1
    for b in data:
        for i in range(8):
            at = (at + (2 if b >> i & 1 else 1)) % 3
            out.append(at)
    return out


# the worked examples of the sheet
assert seal([0x25, 0x01, 0x2C]) == [0x98, 0x6F]
assert seal([0xDA, 0x00, 0xF0, 0x01, 0x04], (0x98, 0x6F)) == [0x79, 0x2B]
assert steps([0x25]) == [0, 1, 0, 1, 2, 1, 2, 0]
assert steps([0xDA]) == [2, 1, 2, 1, 0, 1, 0, 2]


def hexed(data):
    return " ".join("%02X" % b for b in data) or "nothing"


# ---- what happens ----
def transactions(rng):
    dry = set(rng.sample(range(N), 2))      # exchanges in which nothing is available
    out = []
    for k in range(N):
        if k in dry:
            stock = rng.randint(1, 2000)
            reserve = stock + rng.randint(0, 500)
        else:
            stock = rng.randint(200, 4000)
            reserve = rng.randint(0, stock - 100)
        out.append({"lot": rng.randint(0, 65535), "model": rng.randint(0, 255), "stock": stock,
                    "reserve": reserve, "label": rng.sample(range(256), 8)})
    return out


def make_plan(rng, txns):
    """One call per exchange. Every important case occurs in every run."""
    n = len(txns)
    free = [max(0, t["stock"] - t["reserve"]) for t in txns]
    case = {rng.choice([k for k in range(n) if free[k] == 0]): "dry"}
    wet = rng.sample([k for k in range(n) if free[k] > 0], 3)
    case.update(zip(wet, ("full", "exact", "part")))
    others = ["who", "who", "tell short", "tell long", "peek", "peek wrap"]
    rng.shuffle(others)
    case.update(zip([k for k in range(n) if k not in case], others))
    tags = rng.sample(range(64), n)
    plan = []
    for k, txn in enumerate(txns):
        c, tag = case[k], tags[k]
        if c == "who":
            kind, body = WHO, []
            answer = [txn["lot"] >> 8, txn["lot"] & 255, txn["model"]]
            result = {"kind": "who", "tag": tag}
        elif c.startswith("tell"):
            kind, answer = TELL, None
            size = rng.randint(1, 3) if c == "tell short" else rng.randint(4, 6)
            body = [rng.randint(0, 255) for _ in range(size)]
            result = {"kind": "tell", "tag": tag, "text": list(body)}
        elif c.startswith("peek"):
            kind = PEEK
            if c == "peek":
                first = rng.randint(0, 7)
                count = rng.randint(1, 8 - first)
            else:
                count = rng.randint(2, 8)
                first = rng.randint(9 - count, 7)
            body = [16 * count + first]
            answer = [txn["label"][(first + i) % 8] for i in range(count)]
            result = {"kind": "peek", "tag": tag, "first": first, "count": count}
        else:
            kind = TAKE
            asked = {"dry": lambda: rng.randint(1, 4095),
                     "full": lambda: rng.randint(1, free[k] - 1),
                     "exact": lambda: free[k],
                     "part": lambda: rng.randint(free[k] + 1, 4095)}[c]()
            granted = min(asked, free[k])
            left = txn["stock"] - granted
            body = [asked >> 8, asked & 255]
            answer = [granted >> 8, granted & 255, left >> 8, left & 255]
            result = {"kind": "take", "tag": tag, "asked": asked, "granted": granted}
        call = [4 * tag + kind] + body
        check_field = seal(call)
        reply = None
        if answer is not None:
            reply = [call[0] ^ 255] + answer
            reply += seal(reply, check_field)
        plan.append({"kind": kind, "call": call + check_field, "reply": reply, "result": result})
    return plan


# ---- the station ----
def quiet(w, text):
    """The device must not have pulled LINE since the end of its last reply."""
    for t, d in w.drives["LINE"]:
        if d == 0 and t > w.log["free"]:
            w.fail(text)


def quiet_before(w, k):
    """Same, for the time before call k (k may be the number of exchanges: the end of the run)."""
    if k == 0:
        quiet(w, "before exchange 0: the device pulled LINE low without a call")
    elif w.log["plan"][k - 1]["kind"] == TELL:
        quiet(w, "exchange %d: the device pulled LINE low after a TELL, which must not be answered" % (k - 1))
    else:
        quiet(w, "exchange %d: the device pulled LINE low again after the end of its reply" % (k - 1))


def send(w, data):
    def around(nominal):
        return w.span(nominal - TOL, nominal, nominal + TOL)

    w.drive("LINE", 0)
    yield from w.sleep(around(OPEN))
    low = False
    for x in [1] + steps(data):
        if low:
            w.drive("LINE", 0)
        else:
            w.release("LINE")
        yield from w.sleep(around(LENGTHS[x]))
        low = not low
    w.drive("LINE", 0)
    yield from w.sleep(around(CLOSE))
    w.release("LINE")


def receive(w, k, start):
    """Reads one message that began with a falling edge at tick ``start``. Returns its bytes and its last edge."""
    def near(d, nominal):
        return abs(d - nominal) <= TOL + GRACE

    seen, last, returned = [], start, None
    while True:
        low = len(seen) % 2 == 0
        t = yield from w.edge("LINE", "any", 170 if low else 400)
        while t is None and low and w.t < last + 400:       # perhaps the closing mark: has transact returned?
            if returned is None and w.done >= k:
                returned = w.t
            t = yield from w.edge("LINE", "any", 1)
        if t is None:
            w.fail("exchange %d: LINE stayed %s for more than 400 ticks inside the reply, before a closing mark"
                   % (k, "high" if w.level("LINE") else "low"))
        d, last = t - last, t
        i = len(seen)
        seen.append(d)
        if i == 0:
            if not near(d, OPEN):
                w.fail("exchange %d: the opening mark of the reply lasts %d ticks, not 292 to 308" % (k, d))
        elif i == 1:
            if not near(d, LENGTHS[1]):
                w.fail("exchange %d: the reference interval of the reply lasts %d ticks, not 92 to 108" % (k, d))
        elif i % 2 == 0 and d >= 170:
            if not near(d, CLOSE):
                w.fail("exchange %d: the closing mark of the reply lasts %d ticks, not 192 to 208" % (k, d))
            break
        elif not any(near(d, x) for x in LENGTHS):
            w.fail("exchange %d: bit interval %d of the reply lasts %d ticks, which is neither S, M nor L"
                   % (k, i - 2, d))
        if i > 200:
            w.fail("exchange %d: the reply does not end" % k)
    bits, at = [], 1
    for i, d in enumerate(seen[2:-1]):
        x = [near(d, y) for y in LENGTHS].index(True)
        if x == at:
            w.fail("exchange %d: bit interval %d of the reply has the same length (%s) as the interval before it"
                   % (k, i, NAMES[x]))
        bits.append(0 if (x - at) % 3 == 1 else 1)
        at = x
    if len(bits) % 8:
        w.fail("exchange %d: the reply has %d bits, which is not a whole number of bytes" % (k, len(bits)))
    data = [sum(b << j for j, b in enumerate(bits[i:i + 8])) for i in range(0, len(bits), 8)]
    if returned is not None and returned < last - GRACE:
        w.fail("exchange %d: transact returned before the last rising edge of the reply" % k)
    return data, last


def compare(w, k, item, got):
    want, name = item["reply"], KIND[item["kind"]]
    if len(got) != len(want):
        w.fail("exchange %d: wrong reply to %s: %d bytes were sent instead of %d" % (k, name, len(got), len(want)))
    if got[0] != want[0]:
        w.fail("exchange %d: wrong reply to %s: the head is %02X instead of %02X" % (k, name, got[0], want[0]))
    if got[1:-2] != want[1:-2]:
        w.fail("exchange %d: wrong reply to %s: the body is %s instead of %s"
               % (k, name, hexed(got[1:-2]), hexed(want[1:-2])))
    if got[-2:] != want[-2:]:
        w.fail("exchange %d: wrong reply to %s: the check field is %s instead of %s"
               % (k, name, hexed(got[-2:]), hexed(want[-2:])))


def station(w, plan):
    for k, item in enumerate(plan):
        yield from w.begun(k)
        ready = w.t
        yield from w.sleep(w.span(60, 400, 2000) - 1)       # the edge comes one tick after drive()
        quiet_before(w, k)
        start = w.t + 1
        w.log["start"].append(start)
        yield from send(w, item["call"])
        yield from w.sleep(1)
        end = w.t
        quiet(w, "exchange %d: the device pulled LINE low while the station was sending" % k)
        falls = [t for t, v in w.edges("RDY", ready) if v == 0]
        if not falls or falls[0] > start + RDY_MAX + GRACE:
            w.fail("exchange %d: RDY did not go low within 400 ticks after the first edge of the call" % k)
        if falls[0] < start - GRACE:
            w.fail("exchange %d: RDY went low before the call began" % k)
        if w.done >= k:
            w.fail("exchange %d: transact returned before the last rising edge of the call" % k)
        if item["reply"] is not None:
            t = yield from w.edge("LINE", "fall", REPLY_MAX + GRACE)
            if t is None:
                w.fail("exchange %d: no reply to %s began within 480 ticks after the call"
                       % (k, KIND[item["kind"]]))
            if t - end < REPLY_MIN - GRACE:
                w.fail("exchange %d: the reply began %d ticks after the call, earlier than 120" % (k, t - end))
            got, end = yield from receive(w, k, t)
            compare(w, k, item, got)
            w.log["free"] = end
        w.log["end"].append(end)


def clerk(w, n):
    """Notes when the user asked for each exchange."""
    for k in range(n):
        while w.txn < k:
            yield ("c", ("*",), None)
        w.log["called"].append(w.t)


def peers(w, txns):
    plan = make_plan(w.rng, txns)
    w.log.update(plan=plan, start=[], end=[], called=[], free=-1)
    return [clerk(w, len(txns)), station(w, plan)]


# ---- after the run ----
def check(w, txns, replies):
    plan, end, called = w.log["plan"], w.log["end"], w.log["called"]
    n = len(txns)
    if len(end) < n:
        k = len(end)
        if len(w.log["start"]) > k:
            w.fail("exchange %d: transact returned before the exchange was over" % k)
        w.fail("exchange %d was never carried out" % k)
    quiet_before(w, n)
    if w.trace["RDY"][0][1]:
        w.fail("RDY was high before the first exchange was asked for")
    edges = w.edges("RDY")
    for k in range(n):
        rises = [t for t, v in edges[2 * k:2 * k + 1] if v]
        if not rises or len(edges) < 2 * k + 2:
            w.fail("exchange %d: RDY did not rise and fall once" % k)
        if rises[0] < called[k] - GRACE:
            w.fail("exchange %d: RDY went high before transact was called for it" % k)
    if len(edges) > 2 * n:
        w.fail("RDY changed again after the last exchange")
    if len(replies) != n:
        w.fail("transact returned %d times instead of %d" % (len(replies), n))
    for k in range(n):
        if replies[k] != plan[k]["result"]:
            w.fail("exchange %d: transact returned %r instead of %r" % (k, replies[k], plan[k]["result"]))
