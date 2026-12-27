"""Selvedge link: the yarn-tension head ("the device"), built from sheet.md alone.

Times: d sees every edge LAG ticks late, and what d drives is on the wire one tick later. All ticks computed here are
ticks on the wire, so a change meant for tick x is made at x - 1.
"""
LAG = 3
RAILS = ("P", "Q")
CELLS = {"0": (0, 1), "1": (1, 0), "M": (0, 0), "B": (1, 1)}        # cell -> levels of P, Q
NAMES = {levels: cell for cell, levels in CELLS.items()}
GAUGE, TARGET, HALT = 3, 5, 10
ARG_ROWS = {GAUGE: 1, TARGET: 3, HALT: 0}
DONE, UNKNOWN, REFUSED = 0, 1, 2
ALL_HEADS = 15


# ---- rows and check bits (section 4) ----
def edge_bit(r, bits):
    """Column 4 of row r: odd number of ones in even rows, even number in odd rows."""
    return (sum(bits) + (1 if r % 2 == 0 else 0)) % 2


def slant(rows):
    """X0 to X4 over complete rows, edge bits included."""
    return [sum(row[(j + r) % 5] for r, row in enumerate(rows)) % 2 for j in range(5)]


def number(bits):
    n = 0
    for b in bits:
        n = n * 2 + b
    return n


def encode_reply(numbers):
    rows = []
    for r, n in enumerate(numbers):
        bits = [n >> 3 & 1, n >> 2 & 1, n >> 1 & 1, n & 1]
        rows.append(bits + [edge_bit(r, bits)])
    rows.append([1 - x for x in slant(rows)])
    return ["M"] + [str(b) for row in rows for b in row] + ["M"]


def decode_request(cells):
    """Cells between the Marks -> the row numbers, or None if the request is damaged."""
    if "B" in cells or len(cells) % 5 or len(cells) < 15:
        return None
    bits = [int(c) for c in cells]
    rows = [bits[i:i + 5] for i in range(0, len(bits), 5)]
    check = rows.pop()
    if any(row[4] != edge_bit(r, row[:4]) for r, row in enumerate(rows)) or check != slant(rows):
        return None
    numbers = [number(row[:4]) for row in rows]
    if ARG_ROWS.get(numbers[1], len(numbers) - 2) != len(numbers) - 2:
        return None
    return numbers


# ---- meaning of a request (sections 5, 6 and 10) ----
def judge_request(numbers, txn):
    """-> (result without "replied", reply code or None if foreign, 12-bit reply value or None)"""
    head, kind, args = numbers[0], numbers[1], numbers[2:]

    def result(status, value, kind=kind):
        return {"status": status, "kind": kind, "value": value}

    if head not in (txn["head"], ALL_HEADS):
        return result("foreign", head, None), None, None
    if kind == GAUGE:
        if args[0] > 1:
            return result("refused", args[0]), REFUSED, None
        value = txn["peak"] if args[0] else txn["tension"]
        return result("done", value), DONE, value
    if kind == TARGET:
        target = args[0] << 8 | args[1] << 4 | args[2]
        nearest = min(max(target, txn["low"]), txn["high"])
        if nearest != target:
            return result("refused", target), REFUSED, nearest
        return result("done", target), DONE, target
    if kind == HALT:
        return result("done", None), DONE, None
    return result("unknown", None), UNKNOWN, None


# ---- wires ----
def set_rails(d, now, cell, start, lo, nominal, hi):
    """Bring the rails to a cell, each changing rail at its own time inside start + lo..hi. ``now``: our own drive."""
    jobs = sorted((start + d.span(lo, nominal, hi), name, level)
                  for name, level in zip(RAILS, CELLS[cell]) if now[name] != level)
    for tick, name, level in jobs:
        yield from d.until(tick - 1)
        if level:
            d.release(name)
        else:
            d.drive(name, 0)
        now[name] = level


def lower_ready(d):
    """RDY falls between the first Mark on the rails and 400 ticks after the first rise of CLK (J, section 8)."""
    while d.level("P") or d.level("Q"):
        yield from d.change(RAILS)
    mark = d.t - LAG
    x = d.span(-80, 100, 400)               # relative to the first rise, which comes at most 80 ticks after the Mark
    if x < 0:
        yield from d.until(mark + 80 + x - 1)
    else:
        rise = (yield from d.edge("CLK", "rise")) - LAG
        yield from d.until(rise + x - 1)
    d.drive("RDY", 0)


def receive(d):
    """Returns the cells between the Marks and the tick of the last fall of CLK."""
    yield from d.edge("CLK", "rise")        # the first Mark
    cells = []
    while True:
        yield from d.edge("CLK", "rise")
        cell = NAMES[d.level("P"), d.level("Q")]
        if cell == "M":
            break
        cells.append(cell)
    last = (yield from d.edge("CLK", "fall")) - LAG
    return cells, last


def send(d, cells, last):
    now = {"P": 1, "Q": 1}
    yield from set_rails(d, now, cells[0], last, 40, 95, 150)       # the claim (H)
    for cell in cells[1:] + ["B"]:                                  # "B": both rails let go after the last Mark
        fall = (yield from d.edge("CLK", "fall")) - LAG
        yield from set_rails(d, now, cell, fall, 0, 15, 30)         # I; the lag makes 4 the earliest possible
    yield from d.sleep(LAG + 1)                                     # now the rails are seen to be free


# ---- interface of softbench.py ----
def setup(d):
    d.drive("RDY", 0)
    d.release("P")
    d.release("Q")
    d.mem["misses"] = 0


def transact(d, txn, k):
    d.spawn(lower_ready(d))
    d.drive("RDY", 1)
    cells, last = yield from receive(d)

    numbers = decode_request(cells)
    if numbers is None:
        d.mem["misses"] += 1
        return {"status": "damaged", "kind": None, "value": None, "replied": 0}

    result, code, value = judge_request(numbers, txn)
    if code is None or numbers[0] == ALL_HEADS:
        return {**result, "replied": 0}

    reply = [txn["head"], code, min(d.mem["misses"], 15)]
    if value is not None:
        reply += [value >> 8 & 15, value >> 4 & 15, value & 15]
    yield from send(d, encode_reply(reply), last)
    d.mem["misses"] = 0
    return {**result, "replied": 1}
