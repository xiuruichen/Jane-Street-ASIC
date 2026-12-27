PINS = {"P": 0, "Q": 1, "CLK": 8, "RDY": 13}
LOG, E0TX = 0, 32
misses = 0


def setup(kit):
    global misses
    misses = 0
    kit.load(0, kit.assemble("wire.pasm"), tx_ring=(E0TX, 32), rx_dest=1)
    kit.load(1, kit.assemble("brain.pasm"), tx_ring=(LOG, 24), rx_dest=0)


def rot(v, n):
    n %= 5
    return (v << n | v >> 5 - n) & 31


def row(r, v):
    return v << 1 | (bin(v).count("1") + r + 1) % 2


def fold(rows):
    x = 0
    for r, c in enumerate(rows):
        x ^= rot(c, r)
    return x


def join(cells):
    v = 0
    for c in cells:
        v = v << 5 | c
    return v


def nibbles(v):
    return [v >> 8, v >> 4 & 15, v & 15]


def reply(numbers):
    rows = [row(r, v) for r, v in enumerate(numbers)]
    rows.append(fold(rows) ^ 31)
    n = 5 * len(rows)
    v = (n - 1 << n | join(rows)) << 64 - 17 - n
    return [v >> 32, v & 0xFFFFFFFF]


def transact(kit, txn):
    global misses
    h = kit.host
    head, low, high = txn["head"], txn["low"], txn["high"]
    m = min(misses, 15)
    own = row(0, head)
    blocks = []
    for code, value in ((0, txn["tension"]), (0, txn["peak"]), (2, None), (2, low), (2, high), (0, None), (1, None)):
        blocks += reply([head, code, m] + (nibbles(value) if value is not None else []))
    first = [own, row(1, 0), row(2, m)]
    blocks.append(34 << 15 | join(first))
    k = 31 ^ fold(first) ^ fold([0, 0, 0, 1, 1, 1]) ^ rot(own ^ rot(row(1, 5), 1), 1)
    y = own | own << 5 | join([1, 1, 1]) << 10 | 1 << 25 | rot(k, 4) << 26
    lo, hi = (join([row(i + 3, v) for i, v in enumerate(nibbles(t))]) for t in (low, high))
    h.ctrl(halt=3)
    h.ctrl(restart=3)
    h.write_reg(0x0C, 0xFF)
    h.tx_push(0, blocks)
    h.tx_push(1, [y, hi + 1 << 15 | lo])
    h.start(3)
    while not h.status() >> 22 & 1:
        kit.run(300)

    def result(status, kind=None, value=None, replied=0):
        return {"status": status, "kind": kind, "value": value, "replied": replied}

    rows = []
    for w in h.read_dmem(LOG + 2, 8):
        if w & 3 == 1:
            break
        if w & 3 == 3:
            rows = []
            break
        rows.append(w >> 22)
    num = [c >> 1 for c in rows[:-1]]
    if (len(num) < 2 or [row(r, v) for r, v in enumerate(num)] != rows[:-1] or fold(rows[:-1]) != rows[-1]
            or {3: 3, 5: 5, 10: 2}.get(num[1], len(num)) != len(num)):
        misses += 1
        return result("damaged")
    to, kind, arg = num[0], num[1], num[2:]
    if to not in (head, 15):
        return result("foreign", None, to)
    replied = int(to == head)
    if replied:
        misses = 0
    if kind == 3:
        if arg[0] < 2:
            return result("done", 3, txn["peak" if arg[0] else "tension"], replied)
        return result("refused", 3, arg[0], replied)
    if kind == 5:
        v = arg[0] << 8 | arg[1] << 4 | arg[2]
        return result("done" if low <= v <= high else "refused", 5, v, replied)
    if kind == 10:
        return result("done", 10, None, replied)
    return result("unknown", kind, None, replied)
