"""RINGSTEP: a correct device, with planted faults."""

FAULTS = {
    "digits_reversed": "wrong return value",        # most significant digit first
    "ring_binary": "wrong return value",            # P1 P0 read as a plain binary number
    "falling_edge": "wrong return value",           # samples when PACE falls
    "silence_short": "wrong return value",          # takes a breath for a cut
    "position_kept": "wrong return value",          # does not start from position 0 again
    "partial_word": "wrong return value",           # hands over the unclosed word of a cut message
    "foreign_words": "wrong return value",          # answers a message for another hoist as its own
    "kind_before_cut": "wrong return value",        # reports a cut message of a reserved kind as unknown
    "cut_too_soon": "transact returned before the exchange was over",   # takes 700 ticks of silence for a cut
    "return_too_soon": "transact returned before the exchange was over",    # does not wait for the last fall of PACE
    "last_left_out":"wrong return value",          # does not take part in the last exchange
    "ready_late": "READY went low",                 # READY falls after its limit
    "ready_early": "READY went high",               # READY rises before the next transact
}

POSITION = {(0, 0): 0, (0, 1): 1, (1, 1): 2, (1, 0): 3}     # P1, P0
LAST = 9                                                    # the judge always runs ten exchanges


def setup(d):
    d.drive("READY", 0)


def lower_ready(d):
    yield from d.sleep(240 if d.fault == "ready_late" else d.span(1, 20, 180))
    d.drive("READY", 0)


def value(d, digits):
    out = 0
    for x in (digits if d.fault == "digits_reversed" else reversed(digits)):
        out = out * 3 + x
    return out


def transact(d, txn, k):
    if d.fault == "last_left_out" and k == LAST:
        return None
    which = "fall" if d.fault == "falling_edge" else "rise"
    before = d.mem.get("position", 0) if d.fault == "position_kept" else 0
    words, digits, cut = [], [], False
    d.drive("READY", 1)
    yield from d.edge("PACE", which)
    d.spawn(lower_ready(d))
    while True:
        p1, p0 = d.level("P1"), d.level("P0")
        now = p1 * 2 + p0 if d.fault == "ring_binary" else POSITION[p1, p0]
        step, before = (now - before) % 4, now
        if step:
            digits.append(step - 1)
        elif digits:
            words.append(value(d, digits))
            digits = []
        else:
            break
        silence = {"silence_short": 450, "cut_too_soon": 700}.get(d.fault) or d.span(800, 1000, 1200)
        if (yield from d.edge("PACE", which, silence)) is None:
            cut = True
            break
    d.mem["position"] = before
    if not cut and d.fault != "return_too_soon":
        yield from d.wait("PACE", 0)
    if cut and digits and d.fault == "partial_word":
        words.append(value(d, digits))
    if d.fault == "ready_early":
        yield from d.sleep(200)                     # after lower_ready
        d.drive("READY", 1)

    kind, rest = (words[0], words[1:]) if words else (None, [])
    if cut and not (d.fault == "kind_before_cut" and kind is not None and kind > 3):
        status = "cut"
    elif kind is None or kind > 3:
        status = "unknown"
    elif kind < 3 and rest[:1] not in ([0], [txn["hoist"]]) and d.fault != "foreign_words":
        status, rest = "other", []
    else:
        status = "cue"
    return {"status": status, "kind": kind, "words": rest}
