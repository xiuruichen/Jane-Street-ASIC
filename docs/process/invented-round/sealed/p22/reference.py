"""A correct Ringstep device, with planted faults."""

FAULTS = {
    "bad_check": "check field",
    "digit_order": "message type",
    "quintet_order": "value field",
    "tally_no_wrap": "flags field",
    "short_setup": "setup time",
    "short_hold": "hold time",
    "impatient": "before ACK",
    "no_closing": "closing step",
    "skip_last": "no frame",
    "wrong_return": "returned a wrong value",
}

LAST = 9        # number of the last exchange of a run
ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ .,-/?"


def setup(d):
    for name in ("D0", "D1", "D2", "REQ"):
        d.drive(name, 0)


def split(number, count):
    out = []
    for _ in range(count):
        out.append(number % 32)
        number //= 32
    return out


def characters(txn, number, fault):
    tally = number if fault == "tally_no_wrap" else number % 8
    flags = tally + 8 * txn["urgent"]
    kind = txn["kind"]
    if kind == "beacon":
        return [32, flags] + split(txn["station"], 2)
    if kind == "sample":
        value = split(txn["value"] % (1 << 20), 4)
        if fault == "quintet_order":
            value.reverse()
        return [33, flags, txn["channel"]] + value
    if kind == "series":
        out = [34, flags, txn["channel"], len(txn["values"])]
        for v in txn["values"]:
            out += split(v, 2)
        return out
    return [35, flags, len(txn["text"])] + [ALPHABET.index(c) for c in txn["text"]]


def check_of(chars):
    s = 341
    for c in chars:
        y = (45 * (s ^ c) + 7) & 1023
        s = ((y & 31) << 5) | (y >> 5)
    return s


def positions(chars, fault):
    p, out = 7, [7]
    for c in chars:
        digits = divmod(c, 6)
        if fault == "digit_order":
            digits = digits[::-1]
        for g in digits:
            p = (p + g + 1) % 8
            out.append(p)
    out.append(p if fault == "no_closing" else 0)
    return out


def transact(d, txn, k):
    fault = d.fault
    number = d.mem.get("number", 0)
    d.mem["number"] = number + 1
    chars = characters(txn, number, fault)
    check = check_of(chars)
    sent = check ^ 1 if fault == "bad_check" else check
    steps = positions(chars + split(sent, 2), fault)
    if fault == "skip_last" and k == LAST:
        return {"steps": len(steps), "check": check}

    level, count = 0, 0
    for i, p in enumerate(steps):
        if i:
            if fault == "short_setup":
                yield from d.sleep(60)
            elif fault != "short_hold":
                yield from d.sleep(d.span(10, 24, 60))
        for bit, name in enumerate(("D0", "D1", "D2")):
            d.drive(name, (p >> bit) & 1)
        yield from d.sleep(6 if fault == "short_setup" else d.span(28, 42, 90))
        level ^= 1
        d.drive("REQ", level)
        yield from d.wait("ACK", level, 1000 if fault == "impatient" else None)
        count += 1
    return {"steps": count - 1 if fault == "wrong_return" else count, "check": check}
