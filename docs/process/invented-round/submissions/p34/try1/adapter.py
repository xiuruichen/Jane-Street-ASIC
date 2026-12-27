PINS = dict(L0=0, L1=1, L2=2, L3=3, L4=4)
state = dict(count=0)


def setup(kit):
    state["count"] = 0
    kit.load(0, kit.assemble("send.pasm"), tx_ring=(0, 64))
    kit.host.start(1)
    kit.run(100)


def transact(kit, txn):
    h = kit.host
    n = state["count"]
    state["count"] = n + 1
    seq = (n - 1) % 7 + 1 if n else 0
    kind = ["alive", "reading", "burst", "event"].index(txn["type"])
    if kind == 0:
        body = [(txn["uptime"], 2)]
    elif kind == 3:
        body = [(txn["code"], 1), (txn["time"], 3)]
    else:
        body = [(txn["channel"] << 4 | txn["scale"] & 15, 1)]
        if kind == 1:
            body += [(txn["value"], 2)]
        else:
            body += [(txn["interval"], 1)] + [(v, 2) for v in txn["samples"]]
    nib = [v >> 4 * i & 15 for v, b in body for i in range(2 * b - 1, -1, -1)]
    nib = [kind, txn["urgent"] << 3 | seq, txn["probe"], len(nib) // 2] + nib
    r = 0x6C3
    for v in nib:
        for i in (3, 2, 1, 0):
            f = r >> 11 ^ v >> i & 1
            r = r << 1 & 0xFFF ^ (0x9A5 if f else 0)
    nib += [r >> 8, r >> 4 & 15, r & 15]
    level, words = 31, []
    for i, v in enumerate(nib):
        level ^= v if bin(v).count("1") > 2 else 31 ^ v
        if i % 6 == 0:
            words.append(0)
        words[-1] |= level << 5 * (i % 6)
    h.write_reg(0x0C, 0xFF)
    h.tx_push(0, [len(nib) - 1] + words)
    while not (h.status() >> 16) & 1:
        kit.run(300)
    return dict(seq=seq, check=r)
