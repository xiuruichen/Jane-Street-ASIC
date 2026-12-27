"""A correct HOPLINE station, with planted faults."""

FAULTS = {
    "wrong_check": "check field",               # check computed with another start value
    "swapped_bits": "must be 0x",               # hop bit and gap bit exchanged
    "swapped_bytes": "supply",                  # supply sent high byte first
    "bad_gap": "neither short",                 # the fifth step comes 20 ticks late
    "late_copy": "the copy started",            # copy pause too long
    "no_copy": "copy",                          # ALARM sent only once
    "needless_copy": "extra edge",              # LABEL sent twice
    "no_close": "closing edge",                 # the line that is high is left high
    "stuck_sequence": "header byte",            # sequence number stays 0
    "skip_last": "no frame",                    # last exchange is not sent
    "early_return": "before the closing edge",  # returns while the last closing gap is still running
    "wrong_return": "but it must return",       # returns the check value of the first frame, plus one
}

TYPES = {"ALIVE": 0, "READING": 1, "ALARM": 2, "LABEL": 3}


def crc(data, start=0x1A5C):
    r = start
    for byte in data:
        r ^= byte
        for _ in range(8):
            r = (r >> 1) ^ 0x2D49 if r & 1 else r >> 1
    return r


# the worked examples of the sheet
assert crc([0x03]) == 0x2C63 and crc([0x03, 0xA1]) == 0x068E and crc([0x03, 0xA1, 0x4B]) == 0x3EAD


def crc_steps(byte, r):
    """The register after each bit of one byte, exactly as the rule on the sheet is worded."""
    out = []
    for i in range(8):
        f = (r & 1) ^ ((byte >> i) & 1)
        r >>= 1
        if f:
            r ^= 0x2D49
        out.append(r)
    return out


assert crc_steps(0x03, 0x1A5C) == [0x2067, 0x1033, 0x2550, 0x12A8, 0x0954, 0x04AA, 0x0255, 0x2C63]


def body(txn, fault):
    kind = txn["type"]
    if kind == "ALIVE":
        order = "big" if fault == "swapped_bytes" else "little"
        return list(txn["supply"].to_bytes(2, order)) + [txn["temp"] & 0xFF]
    if kind == "ALARM":
        return ([txn["code"]] + list((txn["value"] & 0xFFFF).to_bytes(2, "little"))
                + list(txn["age"].to_bytes(2, "little")))
    if kind == "LABEL":
        return [ord(c) for c in txn["text"]]
    out = [txn["channel"] | (len(txn["samples"]) - 1) << 4]
    acc = held = 0
    for s in txn["samples"]:
        acc |= (s & 0xFFF) << held
        held += 12
        while held >= 8:
            out.append(acc & 0xFF)
            acc >>= 8
            held -= 8
    if held:
        out.append(acc)
    return out


assert body({"type": "READING", "channel": 9, "samples": [-3, 100, 2047]}, None) == [0x29, 0xFD, 0x4F, 0x06, 0xFF, 0x07]


def setup(d):
    d.drive("P", 0)
    d.drive("Q", 0)
    d.mem["seq"] = 0
    d.mem["closed"] = None


def close_later(d, tick):
    yield from d.until(tick)
    d.drive("P", 0)
    d.drive("Q", 0)


def send(d, txn, seq, copy):
    """Send one frame, beginning now. Returns its check value."""
    slow = txn["slow"]
    mark, short, long_ = (320, 120, 200) if slow else (160, 60, 100)
    data = body(txn, d.fault)
    data = [TYPES[txn["type"]] | copy << 2 | slow << 3 | seq << 5, len(data) | txn["station"] << 5] + data
    check = crc(data, 0x3FFF if d.fault == "wrong_check" else 0x1A5C)
    pairs = [(v >> i) & 3 for v in data for i in range(0, 8, 2)] + [(check >> i) & 3 for i in range(0, 14, 2)]

    level = {"P": 1, "Q": 1}
    d.drive("P", 1)
    yield from d.sleep(d.span(mark - 8, mark, mark + 8))
    d.drive("Q", 1)
    line = "Q"
    for n, pair in enumerate(pairs):
        hop, late = pair & 1, pair >> 1
        if d.fault == "swapped_bits":
            hop, late = late, hop
        gap = long_ if late else short
        wait = d.span(gap - 8, gap, gap + 8)
        if d.fault == "bad_gap" and n == 4:
            wait += 20
        yield from d.sleep(wait)
        if hop:
            line = "P" if line == "Q" else "Q"
        level[line] ^= 1
        d.drive(line, level[line])
    end = d.t + d.span(mark - 8, mark, mark + 8)
    if d.fault == "early_return" and (copy or txn["type"] != "ALARM"):
        d.spawn(close_later(d, end))
        d.mem["closed"] = end
        return check
    yield from d.until(end)
    if d.fault != "no_close":
        d.drive("P", 0)
        d.drive("Q", 0)
    d.mem["closed"] = d.t
    return check


def transact(d, txn, k):
    seq = 0 if d.fault == "stuck_sequence" else d.mem["seq"]
    d.mem["seq"] = (d.mem["seq"] + 1) % 8
    if d.fault == "skip_last" and k == 9:               # the test has ten exchanges
        yield from d.sleep(1000)
        return {"seq": seq, "check": 0}
    if d.mem["closed"] is not None:
        yield from d.until(d.mem["closed"] + d.span(600, 800, 3000))
    check = yield from send(d, txn, seq, 0)
    if (txn["type"] == "ALARM" and d.fault != "no_copy") or (txn["type"] == "LABEL" and d.fault == "needless_copy"):
        yield from d.sleep(1400 if d.fault == "late_copy" else d.span(600, 800, 1000))
        check = yield from send(d, txn, seq, 1)
    yield from d.sleep(20)
    if d.fault == "wrong_return":
        check = (check + 1) & 0x3FFF
    return {"seq": seq, "check": check}
