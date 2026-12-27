"""A correct Maypole hub, with planted faults."""
LINES = ("A", "B", "C", "D", "E")
STATES = ("AB", "CD", "AE", "BC", "DE", "AC", "BD", "CE", "AD", "BE")
MARK = 8
LAST = 10                   # number of the last exchange, used by one fault only

FAULTS = {
    "guard_without_row_number": "flaws",        # wrong check rule
    "foot_not_checked": "flaws",                # check digits F0 and F1 ignored
    "bits_reversed": "data",                    # bit order inside the data digits
    "count_halves_swapped": "data",             # word order of the revolution count
    "strain_unsigned": "data",                  # wrong return value
    "ready_low_late": "READY did not go low",   # timing outside the limit
    "ready_high_early": "READY went high again",
    "other_station_reported": "another station",    # reacts to a message for somebody else
    "disturbed_discarded": "returned None",
    "last_left_out": "READY did not go high",
}


def setup(d):
    d.drive("READY", 0)


def state_of(d):
    return STATES.index("".join(n for n in LINES if d.level(n)))


def rot(x):
    return ((x << 1) & 7) | (x >> 2)


def lower_ready(d):
    yield from d.sleep(400 if d.fault == "ready_low_late" else d.span(2, 60, 280))
    d.drive("READY", 0)


def transact(d, txn, k):
    if d.fault == "last_left_out" and k == LAST:
        return None
    state = state_of(d)
    d.drive("READY", 1)

    rows, row, feet = [], [], []
    count, marks = 0, 0
    while len(feet) < 2:
        yield from d.change(LINES)
        if count == 0:
            d.spawn(lower_ready(d))
        count += 1
        yield from d.sleep(d.span(14, 20, 30))              # let all wires of the step settle
        new = state_of(d)
        symbol = (new - state) % 10 - 1
        state = new
        if symbol == MARK:
            marks += 1
        elif marks == 2:
            feet.append(symbol)
        else:
            row.append(symbol)
            if len(row) == 5:
                rows.append(row)
                row = []

    if d.fault == "ready_high_early":
        yield from d.sleep(100)
        d.drive("READY", 1)

    flaws, f0, f1 = 0, 0, 0
    for r, (a, b, c, e, g) in enumerate(rows):
        want = a ^ rot(b) ^ rot(rot(c)) ^ e
        if d.fault != "guard_without_row_number":
            want ^= r
        if want != g:
            flaws |= 1 << r
        f0 ^= a ^ b
        f1 ^= c ^ e
    if d.fault != "foot_not_checked":
        flaws |= (256 if f0 != feet[0] else 0) | (512 if f1 != feet[1] else 0)

    words = []
    for r, digits in enumerate(rows):
        word = 0
        for x in digits[:4]:
            if d.fault == "bits_reversed" and r:
                x = (x & 1) << 2 | (x & 2) | x >> 2
            word = word << 3 | x
        words.append(word)
    head, body = words[0], words[1:]
    kind, station, serial = head >> 9, head >> 5 & 15, head & 31

    if txn["station"] not in (15, station) and d.fault != "other_station_reported":
        return None
    if flaws and d.fault == "disturbed_discarded":
        return None

    if kind == 0:
        data = None
    elif kind == 1:
        signed = d.fault != "strain_unsigned"
        data = [v - 4096 if signed and v & 2048 else v for v in body]
    elif kind == 2:
        hi, lo = body[:2]
        if d.fault == "count_halves_swapped":
            hi, lo = lo, hi
        data = [hi << 12 | lo, body[2]]
    else:
        data = "".join(chr(32 + (v >> 6)) + chr(32 + (v & 63)) for v in body)
    return {"kind": kind, "station": station, "serial": serial, "data": data, "flaws": flaws}
