"""Test for a LADLE cartridge. This file plays the hub."""
from collections import deque

WIRES = {"BEAT": "out", "LINE": "od", "RDY": "out"}
IDLE = {}
READY = "RDY"
MAX_TICKS = 1_200_000
TAIL = 3000

GRACE = 2
LOOK, DRAW, NOTE, TELL = range(4)
CARD, SHORT, GRANT, KEPT = range(4)
CASES = ("look all", "look some", "grant", "exact", "short", "short", "note full", "note some", "tell", "tell")


def check_byte(data):
    c = 0x6D
    for b in data:
        c ^= b
        for _ in range(8):
            c = (c >> 1) ^ 0xD3 if c & 1 else c >> 1
    return c


# the example of the sheet
assert check_byte([0x55, 0x3C, 0x78, 0xF4, 0x00, 0x01, 0x56, 0x7C, 0x01]) == 0x7C, "example on the sheet is wrong"


def low_high(v):
    return [v & 255, v >> 8]


def text_of(data):
    return " ".join("%02X" % b for b in data) or "nothing"


def transactions(rng):
    out = []
    for _ in CASES:
        stock = rng.randint(300, 60000)
        while stock & 255 == stock >> 8:
            stock = rng.randint(300, 60000)
        out.append({"badge": rng.randint(0, 255), "stock": stock, "heat": rng.randint(0, 255),
                    "wear": rng.randint(0, 255), "card": [rng.randint(0, 255) for _ in range(6)]})
    return out


def make_message(rng, case, stock):
    """Request bytes, and what the cartridge's user must get back."""
    tag = rng.randint(0, 7)
    if case.startswith("look"):
        first = 0 if case == "look all" else rng.randint(1, 5)
        kind, body = LOOK, [first]
        result = {"kind": "look", "tag": tag, "from": first}
    elif case.startswith("note"):
        n = 4 if case == "note full" else rng.randint(1, 3)
        kind, body = NOTE, [rng.randint(0, 255) for _ in range(n)]
        result = {"kind": "note", "tag": tag, "text": list(body)}
    elif case == "tell":
        time = rng.randint(0, 65535)
        kind, body = TELL, low_high(time)
        result = {"kind": "tell", "tag": tag, "time": time}
    else:
        amount = {"grant": rng.randint(1, stock - 1), "exact": stock, "short": rng.randint(stock + 1, 65535)}[case]
        kind, body = DRAW, low_high(amount)
        result = {"kind": "draw", "tag": tag, "amount": amount, "granted": int(amount <= stock)}
    return [kind | tag << 2 | len(body) << 5] + body, result


def expected_reply(request, hail, txn):
    """All bytes of the reply, or an empty list if there must be none."""
    kind, tag, body = request[0] & 3, request[0] >> 2 & 7, request[1:]
    if kind == TELL:
        return []
    if kind == LOOK:
        verdict, out = CARD, txn["card"][body[0]:]
    elif kind == NOTE:
        verdict, out = KEPT, []
    else:
        amount = body[0] | body[1] << 8
        if amount > txn["stock"]:
            verdict, out = SHORT, low_high(amount - txn["stock"])
        else:
            verdict, out = GRANT, low_high(txn["stock"] - amount)
    reply = [verdict | tag << 2 | len(out) << 5] + list(out)
    both = [b for pair in zip(request, hail) for b in pair]
    return reply + [check_byte(both + reply)]


def within(w, k, what, value, lo, hi):
    if not lo - GRACE <= value <= hi + GRACE:
        w.fail("exchange %d: %s %d ticks, allowed are %d to %d" % (k, what, value, lo, hi))


def next_beat_edge(w, after, timeout):
    """Tick of the first edge of BEAT later than ``after``, or None."""
    past = w.edges("BEAT", after + 1)
    if past:
        return past[0][0]
    return (yield from w.edge("BEAT", "any", timeout))


def hub(w, txns):
    log = w.log
    for k in range(len(txns)):
        request = log["messages"][k][0]
        bits = [b >> i & 1 for b in request for i in range(8)]
        yield from w.begun(k)
        yield from w.sleep(w.span(100, 800, 2000))
        if w.edges("BEAT", log["last"] + 1):
            w.fail("exchange %d: BEAT moved before the hub had knocked" % k)
        w.drive("LINE", 0)
        knock = log["knock"][k] = w.t + 1

        beats = []
        f = knock
        for i, bit in enumerate(bits):
            r = yield from next_beat_edge(w, f, 400 if i else 1500)
            if r is None:
                w.fail("exchange %d: the request needs %d beats, but BEAT did not rise for beat %d"
                       % (k, len(bits), i + 1))
            if i:
                within(w, k, "in the request BEAT was low for", r - f, 48, 100)
            else:
                within(w, k, "the first beat came after the knock by", r - f, 60, 600)
            yield from w.sleep(w.span(3, 9, 19))
            if bit:
                w.drive("LINE", 0)
            else:
                w.release("LINE")
            f = yield from next_beat_edge(w, r, 400)
            if f is None:
                w.fail("exchange %d: BEAT stayed high in beat %d of the request" % (k, i + 1))
            within(w, k, "in the request BEAT was high for", f - r, 48, 80)
            yield from w.sleep(w.span(3, 9, 19))
            w.release("LINE")
            beats.append((r, f))

        if k not in log["fell"]:
            w.fail("exchange %d: RDY did not go low during the request" % k)
        within(w, k, "RDY went low after the knock by", log["fell"][k] - knock, 0, 300)

        yield from w.until(f + w.span(130, 180, 300) - 1)
        w.drive("LINE", 0)
        yield from w.sleep(w.span(60, 80, 120))
        w.release("LINE")
        end = w.t + 1
        if w.edges("BEAT", f + 1):
            w.fail("exchange %d: BEAT moved between the last beat of the request and the end of the seal" % k)
        if w.done >= k:
            w.fail("exchange %d: transact returned before the end of the seal" % k)
        if w.level("RDY"):
            w.fail("exchange %d: RDY was high before the end of the seal" % k)

        answer = []
        if request[0] & 3 == TELL:
            if (yield from next_beat_edge(w, f, 600)) is not None:
                w.fail("exchange %d: BEAT moved after a TELL, which must not be answered" % k)
        else:
            r = yield from next_beat_edge(w, f, 1000)
            if r is None:
                w.fail("exchange %d: no reply came after the seal" % k)
            within(w, k, "reply deadline: the reply began after the end of the seal by", r - end, 60, 140)
            while r is not None:
                f = yield from next_beat_edge(w, r, 400)
                if f is None:
                    w.fail("exchange %d: BEAT stayed high in the reply" % k)
                within(w, k, "in the reply BEAT was high for", f - r, 48, 80)
                answer.append((r, f))
                if len(answer) > 200:
                    w.fail("exchange %d: the reply does not end" % k)
                # the low half lasts at least 48 ticks; one tick of drive delay and the grace are left out
                yield from w.until(f + 48 - 2 * GRACE)
                if w.done >= k:
                    w.fail("exchange %d: transact returned before the last low half of the reply was over" % k)
                r = yield from next_beat_edge(w, f, 400)
                if r is not None:
                    within(w, k, "in the reply BEAT was low for", r - f, 48, 100)
        log["beats"].append((beats, answer))
        log["last"] = f


def ready_watch(w, txns):
    for k in range(len(txns)):
        yield from w.edge("RDY", "rise")
        if w.txn < k:
            w.fail("exchange %d: RDY went high before transact was called for this exchange" % k)
        if w.txn > k:
            w.fail("exchange %d never took place: RDY did not go high for it" % k)
        yield from w.edge("RDY", "fall")
        if k not in w.log["knock"]:
            w.fail("exchange %d: RDY went low before the hub had knocked" % k)
        w.log["fell"][k] = w.t
    yield from w.edge("RDY", "rise")
    w.fail("RDY went high again after the last exchange, without a call of transact")


def peers(w, txns):
    cases = list(CASES)
    w.rng.shuffle(cases)
    w.log.update(messages=[make_message(w.rng, c, t["stock"]) for c, t in zip(cases, txns)],
                 knock={}, fell={}, beats=[], last=w.t)
    if w.level("BEAT") or w.level("RDY") or w.drives["LINE"][0][1] is not None:
        w.log["bad idle"] = True
    return [ready_watch(w, txns), hub(w, txns)]


def read_bits(w, k, name, beats, drives):
    """Bits the cartridge sent in these beats. Uses up its changes on LINE from the front of ``drives``."""
    bits = []
    for i, (_, f) in enumerate(beats):
        bit = 0
        if drives and drives[0][0] <= f + 16 + GRACE:
            t, _ = drives.popleft()
            within(w, k, "%s, beat %d: the cartridge pulled LINE low after the falling edge of BEAT by"
                   % (name, i + 1), t - f, 0, 16)
            if not drives:
                w.fail("exchange %d: %s, beat %d: the cartridge never let go of LINE" % (k, name, i + 1))
            t, _ = drives.popleft()
            if i + 1 < len(beats):
                within(w, k, "%s, beat %d: the cartridge let go of LINE after the next rising edge of BEAT by"
                       % (name, i + 1), t - beats[i + 1][0], 0, 16)
            else:
                within(w, k, "%s, last beat: the cartridge let go of LINE after the falling edge of BEAT by"
                       % name, t - f, 48, 100)
            bit = 1
        bits.append(bit)
    return bits


def to_bytes(bits):
    return [sum(b << i for i, b in enumerate(bits[n:n + 8])) for n in range(0, len(bits), 8)]


def check(w, txns, replies):
    log = w.log
    if log.get("bad idle"):
        w.fail("after the setup BEAT and RDY must be low and LINE must be let go")
    drives = deque(w.drives["LINE"][1:])
    for k, txn in enumerate(txns):
        if k >= len(log["beats"]):
            if k in log["knock"]:
                w.fail("exchange %d was not complete on the wires when the run ended" % k)
            w.fail("exchange %d never took place: RDY did not go high for it" % k)
        request, result = log["messages"][k]
        beats, answer = log["beats"][k]
        row = [txn["badge"]] + low_high(txn["stock"]) + [txn["heat"], txn["wear"]]
        hail = row[:len(request)]

        got = to_bytes(read_bits(w, k, "hail", beats, drives))
        if got != hail:
            w.fail("exchange %d: the hail was %s, it should be %s" % (k, text_of(got), text_of(hail)))

        want = expected_reply(request, hail, txn)
        bits = read_bits(w, k, "reply", answer, drives)
        if len(bits) != 8 * len(want):
            w.fail("exchange %d: the reply had %d beats, it should have %d" % (k, len(bits), 8 * len(want)))
        got = to_bytes(bits)
        if want:
            if got[0] != want[0]:
                w.fail("exchange %d: the reply header was %02X, it should be %02X" % (k, got[0], want[0]))
            if got[1:-1] != want[1:-1]:
                w.fail("exchange %d: the reply body was %s, it should be %s"
                       % (k, text_of(got[1:-1]), text_of(want[1:-1])))
            if got[-1] != want[-1]:
                w.fail("exchange %d: the check byte was %02X, it should be %02X" % (k, got[-1], want[-1]))
        if k >= len(replies) or replies[k] != result:
            w.fail("exchange %d: transact returned %r, it should return %r"
                   % (k, replies[k] if k < len(replies) else None, result))
    if drives:
        w.fail("the cartridge touched LINE at tick %d, after the last exchange" % drives[0][0])
    if len(w.edges("BEAT")) != 2 * sum(len(a) + len(b) for a, b in log["beats"]):
        w.fail("BEAT had more edges than the exchanges need")
