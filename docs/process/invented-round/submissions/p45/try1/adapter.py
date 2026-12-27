PINS = dict(PLA=0, PLB=1)
state = dict(count=0)


def setup(kit):
    state["count"] = 0
    kit.load(0, kit.assemble("send.pasm"), tx_ring=(0, 64))
    kit.host.start(1)
    kit.run(100)


def frame(bits, lead):
    """Events (levels << 2 | time code) of one frame; lead: bit of the lead wire."""
    level, wire = 3, 3 ^ lead
    out = [lead << 2, level << 2 | 2]
    for x, y in zip(bits[::2], bits[1::2]):
        if x:
            wire ^= 3
        level ^= wire
        out.append(level << 2 | y)
    return out + [2]


def transact(kit, txn):
    h = kit.host
    seq = state["count"] & 7
    state["count"] += 1
    kind = ["reading", "burst", "alarm", "beat"].index(txn["type"])
    f = [(kind, 2), (seq, 3), (txn["station"], 5)]
    copies = 1
    if kind == 0:
        f += [(txn["channel"], 4), (txn["value"], 12)]
    elif kind == 1:
        s = txn["samples"]
        f += [(txn["channel"], 3), (len(s) - 1, 3)] + [(b - a, 8) for a, b in zip([0] + s, s)]
    elif kind == 2:
        f += [(txn["code"], 6), (txn["severity"], 2)]
        copies = 1 + (txn["severity"] > 1)
    else:
        f += [(txn["uptime"], 16), (txn["supply"], 8)]
    bits = [v >> i & 1 for v, n in f for i in range(n - 1, -1, -1)]
    p = [sum(bits[j::7]) & 1 for j in range(7)]
    q = [sum(bits[j::5]) + 1 & 1 for j in range(5)]
    c = [v for a in zip(p, q) for v in a] + p[5:]
    ev = frame(bits + c, 1)
    if copies == 2:
        second = frame(bits + c, 2)
        second[0] |= 3
        ev += second
    words = [sum(e << 4 * i for i, e in enumerate(ev[k:k + 8])) for k in range(0, len(ev), 8)]
    h.write_reg(0x0C, 0xFF)
    h.tx_push(0, [len(ev) - 1] + words)
    while not (h.status() >> 16) & 1:
        kit.run(300)
    return dict(seq=seq, check=int("".join(map(str, c)), 2))
