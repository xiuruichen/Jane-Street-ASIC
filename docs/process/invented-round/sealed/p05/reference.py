"""A correct Selvedge tension head, with planted faults."""

FAULTS = {
    "slant_not_inverted": "slant row of the reply is wrong",
    "edge_always_even": "edge bit of row",
    "late_claim": "claim:",
    "slow_rails": "ticks after CLK fell",
    "low_bit_first": "the reply's",
    "last_left_out": "did not take place",
    "answers_foreign": "must get no reply",
    "answers_all_heads": "must get no reply",
    "ignores_slants": "must get no reply",
    "ignores_row_count": "must get no reply",
    "misses_not_counted": "misses row",
    "returns_nearest": "transact returned",
    "rdy_late": "RDY went low",
}

LAST = 11
MARK, BLANK = "M", "B"
ARGS = {3: 1, 5: 3, 10: 0}


def setup(d):
    d.drive("RDY", 0)
    d.release("P")
    d.release("Q")
    d.mem["misses"] = 0


def put(d, cell):
    if cell in (0, MARK):
        d.drive("P", 0)
    else:
        d.release("P")
    if cell in (1, MARK):
        d.drive("Q", 0)
    else:
        d.release("Q")


def look(d):
    p, q = d.level("P"), d.level("Q")
    if p and q:
        return BLANK
    if not p and not q:
        return MARK
    return 1 if p else 0


def slant_row(rows):
    out = [0] * 5
    for r, row in enumerate(rows):
        for c, bit in enumerate(row):
            out[(c - r) % 5] ^= bit
    return out


def decode(cells, fault):
    """The numbers of the request, or None if it is damaged."""
    if BLANK in cells or len(cells) % 5 or len(cells) < 15:
        return None
    rows = [cells[i:i + 5] for i in range(0, len(cells), 5)]
    slant = rows.pop()
    for r, row in enumerate(rows):
        if sum(row) % 2 != (r + 1) % 2:
            return None
    if slant != slant_row(rows) and fault != "ignores_slants":
        return None
    numbers = [int("".join(map(str, row[:4])), 2) for row in rows]
    if fault not in ("ignores_slants", "ignores_row_count") and ARGS.get(numbers[1], len(numbers) - 2) != len(numbers) - 2:
        return None
    return numbers


def encode(numbers, fault):
    rows = []
    for r, v in enumerate(numbers):
        bits = [int(b) for b in format(v, "04b")]
        if fault == "low_bit_first":
            bits.reverse()
        odd = r % 2 == 0 and fault != "edge_always_even"
        rows.append(bits + [(sum(bits) + odd) % 2])
    flip = 0 if fault == "slant_not_inverted" else 1
    return sum(rows, []) + [b ^ flip for b in slant_row(rows)]


def lower_ready(d):
    yield from d.sleep(500 if d.fault == "rdy_late" else d.span(10, 100, 380))
    d.drive("RDY", 0)


def answer(d, status, kind, value, replied):
    return {"status": status, "kind": kind, "value": value, "replied": replied}


def transact(d, txn, k):
    if d.fault == "last_left_out" and k == LAST:
        yield from d.sleep(100)
        return answer(d, "done", 10, None, 1)
    d.drive("RDY", 1)
    yield from d.edge("CLK", "rise")                    # the first Mark
    d.spawn(lower_ready(d))
    cells = []
    while True:
        yield from d.edge("CLK", "rise")
        cell = look(d)
        if cell == MARK:
            break
        cells.append(cell)
    yield from d.edge("CLK", "fall")

    numbers = decode(cells, d.fault)
    if numbers is None:
        if d.fault != "misses_not_counted":
            d.mem["misses"] = min(15, d.mem["misses"] + 1)
        return answer(d, "damaged", None, None, 0)
    head, kind, args = numbers[0], numbers[1], numbers[2:]
    foreign = head != txn["head"] and head != 15
    if foreign and d.fault not in ("answers_foreign", "ignores_slants"):
        return answer(d, "foreign", None, head, 0)

    status, value, sent = "done", None, None
    if kind == 3 and args:
        if args[0] == 0:
            value = sent = txn["tension"]
        elif args[0] == 1:
            value = sent = txn["peak"]
        else:
            status, value = "refused", args[0]
    elif kind == 5 and len(args) == 3:
        value = args[0] * 256 + args[1] * 16 + args[2]
        sent = max(txn["low"], min(txn["high"], value))
        if sent != value:
            status = "refused"
            if d.fault == "returns_nearest":
                value = sent
    elif kind != 10:
        status = "unknown"
    if head == 15 and d.fault not in ("answers_all_heads", "ignores_slants"):
        return answer(d, status, kind, value, 0)

    reply = [txn["head"], {"done": 0, "unknown": 1, "refused": 2}[status], d.mem["misses"]]
    if sent is not None:
        reply += [sent >> 8, sent >> 4 & 15, sent & 15]
    d.mem["misses"] = 0
    cells = encode(reply, d.fault)
    yield from d.sleep(200 if d.fault == "late_claim" else d.span(40, 90, 140))
    put(d, MARK)
    for cell in cells + [MARK, BLANK]:                  # the last step lets both rails go
        yield from d.edge("CLK", "fall")
        yield from d.sleep(38 if d.fault == "slow_rails" else d.span(2, 11, 24))
        put(d, cell)
    return answer(d, status, kind, value, 1)
