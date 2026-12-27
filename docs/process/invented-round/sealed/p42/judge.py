"""Test for CAIRN, a one-way link from a borehole probe (device) to a recorder (peer). The rules are in sheet.md."""

WIRES = {"WAKE": "out", "STEP": "out", "LA": "out", "LB": "out"}
IDLE = {}
READY = None
MAX_TICKS = 1_200_000
TAIL = 3000

GRACE = 2
GIVE_UP = 200_000
LEAD = (600, 1500)
LONG = (200, 300)
SHORT = (40, 70)
PAUSE = (100, 160)
TAIL_TIME = (100, 300)
REST = 400
SETUP = 20
CODES = {"alive": 0, "reading": 1, "alarm": 2, "note": 3}
RING = {(0, 0): 0, (1, 0): 1, (1, 1): 2, (0, 1): 3}


# ---- the rules of the sheet ----
def _rol(x, n):
    return ((x << n) | (x >> (8 - n))) & 255


def _check_cells(cells):
    p, q = 0x5A, 0xC3
    for c in cells:
        p = _rol(p ^ c, 3)
        q = _rol((q + p) & 255, 1)
    return p, q


# the worked example of the sheet
assert _check_cells([0x68, 0x3C, 0x21, 0xD4, 0xFE, 0xFF]) == (0x2D, 0x38)


def _low_first(value, count):
    return [(value >> (8 * i)) & 255 for i in range(count)]


def _silent(txn):
    return txn["kind"] == "note" and txn["text"] == ""


def _cells(txn, serial):
    kind = txn["kind"]
    if kind == "alive":
        body = _low_first(txn["uptime"], 3) + _low_first(txn["supply"], 2)
    elif kind == "reading":
        body = [16 * txn["channel"] + txn["places"]] + _low_first(txn["value"], 3)
    elif kind == "alarm":
        body = [txn["code"]] + _low_first(txn["age"], 2)
    else:
        body = [ord(ch) for ch in txn["text"]]
    m = len(body) - 1
    cells = [CODES[kind] * 64 + txn["station"] * 8 + serial, m * 16 + 15 - m] + body
    return cells + list(_check_cells(cells))


# ---- what the device's user is told ----
def _number(rng, count):
    """A number of ``count`` cells whose lowest and highest cells differ."""
    while True:
        v = rng.randrange(1 << (8 * count))
        if v & 255 != v >> (8 * (count - 1)):
            return v


def _text(rng, length):
    return "".join(chr(rng.randint(0x20, 0x7E)) for _ in range(length))


def transactions(rng):
    def alive():
        return {"kind": "alive", "station": rng.randint(0, 7), "uptime": _number(rng, 3), "supply": _number(rng, 2)}

    def reading(value):
        return {"kind": "reading", "station": rng.randint(0, 7), "channel": rng.randint(0, 15),
                "places": rng.randint(0, 9), "value": value}

    def alarm():
        return {"kind": "alarm", "station": rng.randint(0, 7), "code": rng.randint(0, 255), "age": _number(rng, 2)}

    def note(length):
        return {"kind": "note", "station": rng.randint(0, 7), "text": _text(rng, length)}

    txns = [alive(), alive(),
            reading(rng.randint(1000, 8388607)), reading(-rng.randint(1000, 8388607)),
            reading(rng.choice([-8388608, 8388607, -1, 0])),
            alarm(), alarm(), note(16), note(rng.randint(1, 9))]
    rng.shuffle(txns)
    # never last, so that a frame follows it and shows whether the serial count stood still
    txns.insert(rng.randint(1, 7), note(0))
    return txns


# ---- the recorder: it only listens ----
def peers(w, txns):
    w.log["begin"] = []

    def recorder():
        for k in range(len(txns)):
            yield from w.begun(k)
            w.log["begin"].append(w.t)

    def patience(k):
        yield from w.begun(k)
        if (yield from w.wait("WAKE", 1, GIVE_UP)) is None:
            w.fail("exchange %d: no frame was sent, WAKE did not rise within %d ticks" % (k, GIVE_UP))

    return [recorder()] + [patience(k) for k, txn in enumerate(txns) if not _silent(txn)]


# ---- verdict ----
def _within(w, k, what, ticks, limits):
    lo, hi = limits
    if not lo - GRACE <= ticks <= hi + GRACE:
        w.fail("exchange %d: %s is %d ticks, allowed are %d to %d" % (k, what, ticks, lo, hi))


def _frame(w, k, txn, want, t0, t1, last_fall):
    """Checks the frame of exchange k on the wires. Returns the tick at which WAKE fell."""
    wake = w.edges("WAKE", t0, t1)
    if not wake:
        w.fail("exchange %d: no frame was sent, WAKE never rose" % k)
    if [v for _, v in wake] != [1, 0]:
        w.fail("exchange %d: WAKE must rise once and fall once, and be low again before the exchange ends, "
               "but it has %d edges" % (k, len(wake)))
    up, down = wake[0][0], wake[1][0]
    if last_fall is not None and up - last_fall < REST - GRACE:
        w.fail("exchange %d: the rest before the WAKE rise is %d ticks, at least %d are needed"
               % (k, up - last_fall, REST))

    # STEP pulses and their parts
    step = w.edges("STEP", t0, t1)
    if not step:
        w.fail("exchange %d: WAKE rose but STEP never moved" % k)
    if step[0][0] < up or step[-1][0] > down:
        w.fail("exchange %d: STEP moved while WAKE was low" % k)
    if len(step) % 2:
        w.fail("exchange %d: STEP is still high at the end of the frame" % k)
    pulses = [(step[i][0], step[i + 1][0]) for i in range(0, len(step), 2)]
    heralds = 0
    while heralds < len(pulses) and pulses[heralds][1] - pulses[heralds][0] > (SHORT[1] + LONG[0]) // 2:
        heralds += 1
    need = 2 if txn["kind"] == "alarm" else 1
    if heralds != need:
        w.fail("exchange %d: the number of heralds (long STEP pulses at the start) is %d, a frame of kind %s needs %d"
               % (k, heralds, txn["kind"], need))
    total = heralds + 4 * len(want) + 1
    if len(pulses) != total:
        w.fail("exchange %d: the frame has %d STEP pulses, but %d are needed (%d heralds, %d cells of 4, closing step)"
               % (k, len(pulses), total, heralds, len(want)))

    # times
    _within(w, k, "the lead from WAKE rise to the first STEP rise", pulses[0][0] - up, LEAD)
    for i, (rise, fall) in enumerate(pulses):
        j = i - heralds                                 # number of the short pulse, negative for heralds
        if j < 0:
            _within(w, k, "STEP high of herald %d" % (i + 1), fall - rise, LONG)
        elif i == total - 1:
            _within(w, k, "STEP high of the closing step", fall - rise, LONG)
        else:
            _within(w, k, "STEP high of pulse %d in cell %d" % (j % 4, j // 4), fall - rise, SHORT)
        if i:
            low = rise - pulses[i - 1][1]
            if j <= 0:
                _within(w, k, "the pause (STEP low) after herald %d" % i, low, PAUSE)
            elif j % 4 == 0:
                _within(w, k, "the pause (STEP low) after cell %d" % (j // 4 - 1), low, PAUSE)
            else:
                _within(w, k, "STEP low before pulse %d in cell %d" % (j % 4, j // 4), low, SHORT)
    _within(w, k, "the tail from the last STEP fall to WAKE fall", down - pulses[-1][1], TAIL_TIME)

    # lanes: when they move
    for name in ("LA", "LB"):
        moves = {}
        i = heralds - 1
        for t, _ in w.edges(name, t0, t1):
            if t < pulses[heralds - 1][1] - GRACE:
                w.fail("exchange %d: %s moved before the last herald had fallen" % (k, name))
            if t >= pulses[-1][0]:
                w.fail("exchange %d: %s moved after the closing step had begun, it must stay 0" % (k, name))
            while i + 1 < total and pulses[i + 1][1] - GRACE <= t:
                i += 1
            if t > pulses[i + 1][0] - SETUP + GRACE:
                w.fail("exchange %d: %s is not steady from %d ticks before a STEP rise until the STEP fall "
                       "(STEP pulse %d of the frame)" % (k, name, SETUP, i + 2))
            moves[i] = moves.get(i, 0) + 1
            if moves[i] > 1:
                w.fail("exchange %d: %s changed more than once in one low time of STEP" % (k, name))

    # lanes: what they say
    where = [RING[w.level_at("LA", rise), w.level_at("LB", rise)] for rise, _ in pulses[heralds:]]
    old, got = 0, []
    for c in range(len(want)):
        value = 0
        for pos in where[4 * c:4 * c + 4]:
            value = value * 4 + ((old - pos) if c % 2 else (pos - old)) % 4
            old = pos
        got.append(value)
    for c, (g, x) in enumerate(zip(got, want)):
        if g != x:
            n = len(want)
            name = ("HEAD cell" if c == 0 else "SIZE cell" if c == 1 else "check cell P" if c == n - 2
                    else "check cell Q" if c == n - 1 else "body cell %d" % (c - 2))
            w.fail("exchange %d: %s (cell %d of the frame) is 0x%02X, but 0x%02X is right" % (k, name, c, g, x))
    if where[-1] != 0:
        w.fail("exchange %d: LA and LB are not both 0 at the closing step" % k)
    return down


def _reply(w, k, reply, want):
    if want is None:
        if reply is not None:
            w.fail("exchange %d: transact returned %r for an empty note, but None is right" % (k, reply))
        return
    good = isinstance(reply, dict) and reply == want and all(type(v) is int for v in reply.values())
    if not good:
        w.fail("exchange %d: transact returned %r, but %r is right" % (k, reply, want))


def check(w, txns, replies):
    begin = w.log["begin"]
    if len(begin) != len(txns) or len(replies) != len(txns):
        w.fail("only %d of %d exchanges were carried out" % (min(len(begin), len(replies)), len(txns)))
    for name in WIRES:
        if w.trace[name][0][1] != 0:
            w.fail("%s is not at its idle level 0 after the setup" % name)
        if w.edges(name, 0, begin[0]):
            w.fail("%s moved before the first exchange was asked for" % name)
    serial, last_fall = 0, None
    for k, txn in enumerate(txns):
        t0 = begin[k]
        t1 = begin[k + 1] if k + 1 < len(txns) else 1 << 60
        if _silent(txn):
            for name in WIRES:
                if w.edges(name, t0, t1):
                    w.fail("exchange %d: nothing may be sent for an empty note, but %s moved" % (k, name))
            _reply(w, k, replies[k], None)
            continue
        want = _cells(txn, serial)
        last_fall = _frame(w, k, txn, want, t0, t1, last_fall)
        _reply(w, k, replies[k], {"serial": serial, "cells": len(want), "check": 256 * want[-2] + want[-1]})
        serial = (serial + 1) % 8
