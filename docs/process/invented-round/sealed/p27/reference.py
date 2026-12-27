"""A correct MOORLINE device, with planted faults."""

FAULTS = {
    "check_not_complemented": "check field",
    "slow_steps": "step interval",
    "figures_reversed": "carries",
    "steps_swapped": "carries",
    "last_left_out": "no message was sent",
    "alarm_sent_once": "number of frames",
    "load_sent_twice": "number of frames",
    "tally_per_frame": "tally",
    "trend_without_sign": "trend",
    "no_homing": "back to low",
    "wake_ends_early": "wake end",
    "wrong_return": "returned",
}

LAST = 9        # number of the last exchange of a run, for the fault "last_left_out"


def setup(d):
    for name in ("WAKE", "LEFT", "RIGHT"):
        d.drive(name, 0)
    d.mem.update(tally=0, rested=0)


def _base8(d, value, count):
    out = []
    for _ in range(count):
        out.append(value % 8)
        value //= 8
    return out if d.fault == "figures_reversed" else out[::-1]


def _body(d, txn):
    kind = txn["kind"]
    if kind == 5:
        return []
    out = [txn["line"]]
    if kind == 1:
        trend = abs(txn["trend"]) if d.fault == "trend_without_sign" else txn["trend"]
        out += _base8(d, txn["tension"], 5) + _base8(d, trend + 256, 3)
    elif kind == 2:
        out += [txn["cause"]] + _base8(d, txn["peak"], 5)
    elif kind == 3:
        out.append(len(txn["text"]) - 1)
        for c in txn["text"]:
            out += _base8(d, ord(c) - 32, 2)
    else:
        out.append(len(txn["readings"]) - 1)
        for r in txn["readings"]:
            out += _base8(d, r, 4)
    return out


def _check(d, figures):
    total, weight = 0, 7
    for f in figures:
        total = (total + (f + 1) * weight) % 4093
        weight += 11
    return total if d.fault == "check_not_complemented" else 4092 - total


def _set(d, at, levels):
    """Bring the lanes to new levels at tick ``at``; levels is a dict of the lanes that change."""
    yield from d.until(at)
    names = list(levels)
    d.drive(names[0], levels[names[0]])
    if len(names) == 2:
        skew = d.span(0, 0, 6)
        if skew:
            yield from d.until(at + skew)
        d.drive(names[1], levels[names[1]])


def _frame(d, at, head, body):
    """Sends one frame whose start mark begins at tick ``at``. Returns (time of the last step, check)."""
    value = _check(d, head + body)
    steps = []
    for f in head + [8] + body + [8] + _base8(d, value, 4):
        pair = [f // 3, f % 3]
        steps += pair[::-1] if d.fault == "steps_swapped" else pair

    yield from _set(d, at, {"LEFT": 1})
    at += d.span(84, 96, 108)
    yield from _set(d, at, {"RIGHT": 1})
    at += d.span(132, 144, 156)
    lanes = {"LEFT": 1, "RIGHT": 1}
    last = at
    for s in steps:
        change = {}
        for name in (("LEFT",), ("RIGHT",), ("LEFT", "RIGHT"))[s]:
            lanes[name] ^= 1
            change[name] = lanes[name]
        yield from _set(d, at, change)
        last = at
        at += 64 if d.fault == "slow_steps" else d.span(40, 48, 56)

    high = {name: 0 for name in lanes if lanes[name]}
    if high and d.fault != "no_homing":
        yield from _set(d, last + d.span(128, 144, 160), high)
    return last, value


def transact(d, txn, k):
    tally = d.mem["tally"]
    d.mem["tally"] = (tally + 1) % 8
    body = _body(d, txn)
    copies = 2 if txn["kind"] == 2 else 1
    if d.fault == "alarm_sent_once":
        copies = 1
    if d.fault == "load_sent_twice" and txn["kind"] == 1:
        copies = 2
    if d.fault == "last_left_out" and k == LAST:
        yield from d.sleep(3000)
        return {"tally": tally, "checks": [0] * copies}

    yield from d.until(d.mem["rested"])
    d.drive("WAKE", 1)
    at = d.t + d.span(240, 300, 360)
    checks = []
    for copy in range(copies):
        sent = (tally + copy) % 8 if d.fault == "tally_per_frame" else tally
        head = [txn["kind"], copy, sent] + _base8(d, txn["station"], 2)
        last, value = yield from _frame(d, at, head, body)
        checks.append(value)
        at = last + d.span(640, 720, 800)
    yield from d.until(last + (180 if d.fault == "wake_ends_early" else d.span(216, 240, 264)))
    d.drive("WAKE", 0)
    d.mem["rested"] = d.t + 400
    yield from d.sleep(10)
    if d.fault == "wrong_return":
        checks[-1] ^= 1
    return {"tally": tally, "checks": checks}
