"""A correct Castwalk device, with planted faults."""

FAULTS = {
    "short_setup": "settled only",              # timing outside the tolerance
    "short_hold": "was held only",              # timing outside the tolerance
    "high_crumb_first": "shows position",       # wrong bit order inside the needle bytes
    "bytes_reversed": "shows position",         # wrong byte order
    "lanes_swapped": "shows position",          # L0 and L2 exchanged
    "no_twin": "shows position",                # equal bytes sent in full
    "padded_course": "shows position",          # course always sent with six crumbs
    "no_home_edge": "home edge is missing",     # STEP left high after an odd count
    "lanes_left": "idle level",                 # lanes not returned to 0 after an even count
    "early_return": "when transact returned",   # returns first, clears the lanes 200 ticks later
    "ignores_took": "was acknowledged",         # waits for the longest ordinary time instead of TOOK
    "time_out": "was acknowledged",             # goes on after 15000 ticks without TOOK
    "skip_last": "no message was sent",         # the last exchange is left out
    "wrong_return": "transact returned",        # the home edge is counted as a step
}

LAST = 10                                       # number of the last exchange of a run


def setup(d):
    for n in ("L0", "L1", "L2", "STEP"):
        d.drive(n, 0)


def number(v):
    out = [v & 3]
    v >>= 2
    while v:
        out.append(v & 3)
        v >>= 2
    return out


def advances(txn, fault):
    """The advances of a message, and the number of twins."""
    kind = txn["kind"]
    if kind == "rack":
        fields = [[int(txn["offset"] < 0)], number(abs(txn["offset"]))]
        return [6] + [c + 1 for c in fields[0]] + [5] + [c + 1 for c in fields[1]] + [7], 0
    if kind == "halt":
        r = txn["reason"]
        return [7, (r & 3) + 1, (r >> 2) + 1, 5] + [c + 1 for c in number(txn["wait"])] + [7], 0
    course = number(txn["course"])
    if fault == "padded_course":
        course += [0] * (6 - len(course))
    out = [5, txn["yarn"] + 1, 5] + [c + 1 for c in course] + [5]
    needles = txn["needles"][::-1] if fault == "bytes_reversed" else txn["needles"]
    twins, before = 0, None
    for b in needles:
        if b == before and fault != "no_twin":
            out.append(6)
            twins += 1
        else:
            shifts = (6, 4, 2, 0) if fault == "high_crumb_first" else (0, 2, 4, 6)
            out += [(b >> s & 3) + 1 for s in shifts]
        before = b
    return out + [7], twins


def lanes(d, pos):
    names = ("L2", "L1", "L0") if d.fault == "lanes_swapped" else ("L0", "L1", "L2")
    for i, n in enumerate(names):
        d.drive(n, pos >> i & 1)


def clear_later(d):
    yield from d.sleep(200)
    lanes(d, 0)


def request(d, pos, level, first=False):
    """One step: lanes, STEP edge, wait for TOOK, hold."""
    lanes(d, pos)
    yield from d.sleep(20 if d.fault == "short_setup" else d.span(46, 60, 120))
    d.drive("STEP", level)
    if d.fault == "ignores_took":
        yield from d.sleep(12000 if first else 900)
    else:
        yield from d.wait("TOOK", level, 15000 if d.fault == "time_out" else None)
    yield from d.sleep(2 if d.fault == "short_hold" else d.span(24, 40, 80))


def transact(d, txn, k):
    moves, twins = advances(txn, d.fault)
    reply = {"steps": len(moves), "twins": twins}
    if d.fault == "skip_last" and k == LAST:
        return reply
    pos = level = 0
    for i, a in enumerate(moves):
        pos = (pos + a) % 8
        level ^= 1
        yield from request(d, pos, level, i == 0)
    if level:
        if d.fault == "wrong_return":
            reply["steps"] += 1
        if d.fault != "no_home_edge":
            yield from request(d, 0, 0)
    elif d.fault == "early_return":
        d.spawn(clear_later(d))
    elif d.fault != "lanes_left":
        lanes(d, 0)
        yield from d.sleep(4)
    return reply
