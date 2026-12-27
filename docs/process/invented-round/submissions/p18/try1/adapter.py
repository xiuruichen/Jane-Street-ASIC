PINS = {"P": 0, "Q": 1}
seq = [0]


def setup(kit):
    kit.load(0, kit.assemble("hop.pasm"), tx_ring=(0, 128))
    kit.host.start(1)
    kit.run(100)
    kit.host.halt(1)
    seq[0] = 0


def check(data):
    r = 0x1A5C
    for b in data:
        for i in range(8):
            f = (r ^ b >> i) & 1
            r = r >> 1 ^ (0x2D49 if f else 0)
    return r


def body(t):
    le = lambda v: [v & 255, v >> 8 & 255]
    if t["type"] == "ALIVE":
        return 0, le(t["supply"]) + [t["temp"] & 255]
    if t["type"] == "READING":
        s, v = t["samples"], 0
        for i, x in enumerate(s):
            v |= (x & 0xFFF) << 12 * i
        return 1, [t["channel"] | len(s) - 1 << 4, *v.to_bytes((3 * len(s) + 1) // 2, "little")]
    if t["type"] == "ALARM":
        return 2, [t["code"], *le(t["value"]), *le(t["age"])]
    return 3, [ord(c) for c in t["text"]]


def frame(data, slow, pause):
    """(levels, time to the next edge) of all edges, check value"""
    short, long, wide = (120, 200, 320) if slow else (60, 100, 160)
    c = check(data)
    bits = [b >> i & 1 for b in data for i in range(8)] + [c >> i & 1 for i in range(14)]
    lv, line, edges, times = 3, 2, [1, 3], [wide]
    for hop, gap in zip(bits[::2], bits[1::2]):
        if hop:
            line ^= 3
        lv ^= line
        edges.append(lv)
        times.append(long if gap else short)
    edges.append(0)
    times += [wide, pause]
    return list(zip(edges, times)), c


def transact(kit, txn):
    typ, load = body(txn)
    s = seq[0]
    seq[0] = s + 1 & 7
    slow = txn["slow"]
    n = len(load) | txn["station"] << 5
    out, c = frame([typ | slow << 3 | s << 5, n, *load], slow, 800)
    if typ == 2:
        more, c = frame([typ | 4 | slow << 3 | s << 5, n, *load], slow, 800)
        out += more
    h = kit.host
    h.write_reg(0x0C, 1)
    h.tx_push(0, [lv | (i == len(out) - 1) << 2 | t // 2 - 7 << 3 for i, (lv, t) in enumerate(out)])
    h.start(1)
    while not h.status() >> 16 & 1:
        kit.run(500)
    h.halt(1)
    return {"seq": s, "check": c}
