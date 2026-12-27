"""A correct STILE device (see sheet.md), with planted faults."""

FAULTS = {
    "wrong_check": "returned",              # weights of the check rule are off
    "ignore_check": "returned",             # damaged messages are passed on as good ones
    "bit_order": "returned",                # first step taken as the high bits
    "byte_order": "returned",               # two-byte numbers taken high byte first
    "check_low_only": "returned",           # high byte of CHECK is not compared
    "check_high_only": "returned",          # low byte of CHECK is not compared
    "no_repeat": "returned",                # a repeat is reported as new
    "repeat_same_kind": "returned",         # a repeat is only recognised if its kind is the same, too
    "repeat_any_earlier": "returned",       # compares with all earlier messages, not only with the latest
    "damaged_erases": "returned",           # a damaged message erases the memory for repeats
    "single_int": "returned",               # a single reading is not returned as a list
    "empty_none": "returned",               # an empty reserved LOAD gives None
    "no_landing": "returned",               # a message without its landing step is passed on as complete
    "early_return": "returned before",      # does not wait for ASK = 0 after SLIP
    "early_patience": "SLIP changed",       # patience already runs before the first step
    "steps_off": "returned",                # wrong number of steps for a broken-off message
    "late_slip": "SLIP rose",               # reacts too late to a broken-off message
    "early_slip": "SLIP rose",              # gives up too early
    "long_slip": "SLIP stayed high",        # pulse too long
    "late_rdy": "RDY fell later",           # RDY stays high too long
    "got_stuck": "GOT was not set to 0",    # no recovery of GOT
    "answer_release": "GOT changed",        # acknowledges the return of ASK, which is not a step
    "skip_last": "not carried out",         # the last exchange is left out
}

LAST = 11              # number of the last exchange of a run, for "skip_last"


def setup(d):
    for name in ("GOT", "SLIP", "RDY"):
        d.drive(name, 0)


def check_field(body, fault):
    slope = 6 if fault == "wrong_check" else 7
    total = 211 * len(body)
    for i, b in enumerate(body, 1):
        total += b * (slope * i + 4)
    return 64006 - total % 64007


def word(lo, hi, fault):
    return lo << 8 | hi if fault == "byte_order" else hi << 8 | lo


def decode(kind, load, fault):
    if kind == 0:
        return None
    if kind == 1:
        words = [word(load[i], load[i + 1], fault) for i in range(0, len(load) - 1, 2)]
        readings = [v - 65536 if v >= 32768 else v for v in words]
        return readings[0] if fault == "single_int" and len(readings) == 1 else readings
    if kind == 2:
        return "".join(map(chr, load))
    if kind == 3 and len(load) == 3:
        return [word(load[0], load[1], fault), load[2]]
    return None if fault == "empty_none" and not load else list(load)


def result(d, values):
    """What the user gets for a complete message."""
    data = []
    for i in range(0, len(values), 3):
        a, b, c = values[i:i + 3]
        data.append(a << 5 | b << 2 | c & 3 if d.fault == "bit_order" else (c & 3) << 6 | b << 3 | a)
    body = data[:-2]
    compared = {"ignore_check": 0, "check_low_only": 0x00FF, "check_high_only": 0xFF00}.get(d.fault, 0xFFFF)
    if ((data[-2] | data[-1] << 8) ^ check_field(body, d.fault)) & compared:
        if d.fault == "damaged_erases":
            d.mem.pop("last", None)
        return {"status": "damaged", "bytes": len(data)}
    kind, serial, source = body[0] >> 5, body[0] & 31, body[1]
    me = (source, serial, kind) if d.fault == "repeat_same_kind" else (source, serial)
    repeat = d.mem.get("last") == me and d.fault != "no_repeat"
    if d.fault == "repeat_any_earlier":
        repeat = me in d.mem.setdefault("all", [])
        d.mem["all"].append(me)
    d.mem["last"] = me
    return {"status": "repeat" if repeat else "ok", "kind": kind, "serial": serial, "source": source,
            "value": decode(kind, body[2:], d.fault)}


def transact(d, txn, k):
    if d.fault == "skip_last" and k == LAST:
        return None
    patience = txn["patience"]
    yield from d.wait("ASK", 0)
    d.drive("RDY", 1)
    if d.fault == "early_patience" and (yield from d.wait("ASK", 1, patience)) is None:
        d.drive("SLIP", 1)
        yield from d.sleep(300)
        d.drive("SLIP", 0)
    yield from d.wait("ASK", 1)
    level, steps, values, ended = 1, 0, [], False
    while True:
        # a step was asked for: ASK has just changed to "level"
        v = d.level("L0") | d.level("L1") << 1 | d.level("L2") << 2
        if level == 0:
            v = 7 - v
        if not ended:
            values.append(v)
            ended = len(values) % 3 == 0 and v >= 4
        if steps == 0:
            yield from d.sleep(900 if d.fault == "late_rdy" else d.span(4, 90, 380))
            d.drive("RDY", 0)
        yield from d.sleep(d.span(2, 40, 250))
        d.drive("GOT", level)
        steps += 1
        if ended and level == 0:
            return result(d, values)
        limit = d.span(patience - 90, patience, patience + 190)
        if d.fault == "late_slip":
            limit = patience + 700
        if d.fault == "early_slip":
            limit = patience - 400
        level = 1 - level
        if (yield from d.wait("ASK", level, limit)) is None:
            break

    # the message was broken off
    d.drive("SLIP", 1)
    if d.fault != "got_stuck":
        d.drive("GOT", 0)
    yield from d.sleep(700 if d.fault == "long_slip" else d.span(208, 300, 392))
    d.drive("SLIP", 0)
    stuck_high = d.level("ASK") == 1
    if d.fault != "early_return":
        yield from d.wait("ASK", 0)
    if ended and d.fault == "no_landing":
        return result(d, values)
    if stuck_high and d.fault == "answer_release":
        d.drive("GOT", 1)
        yield from d.sleep(100)
        d.drive("GOT", 0)
    return {"status": "broken", "steps": steps + 1 if d.fault == "steps_off" else steps}
