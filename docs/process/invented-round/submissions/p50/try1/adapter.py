PINS = {"BEAT": 13, "LEFT": 0, "RIGHT": 1}
LOG, E0TX = 0, 64           # DMEM: E1's queue is also the log of the answers


def setup(kit):
    kit.load(0, kit.assemble("wire.pasm"), tx_ring=(E0TX, 32), rx_dest=1)
    kit.load(1, kit.assemble("brain.pasm"), tx_ring=(LOG, 64))
    kit.host.start(1)       # both lanes released; then it waits for its queue
    kit.run(100)
    kit.host.halt(1)


def digits(kind, port, amount, ticket):
    return [kind, port, amount >> 6, amount >> 3 & 7, amount & 7, ticket >> 3, ticket & 7]


def check(d, start):
    return 63 - (start + sum(w * x for w, x in zip((1, 3, 5, 7, 9, 11, 13), d))) % 64


def judge(words, port):
    """good answer -> (kind, amount, ticket), damaged -> None"""
    v = [3 * (w >> 2) + (w & 3) - 5 if w >> 2 and w & 3 else -2 for w in words]
    if v[0] != -1 or min(v[1:]) < 0:
        return None
    d, c = v[1:8], v[8] * 8 + v[9]
    if check(d, 42) != c or d[1] != port:
        return None
    return d[0], d[2] * 64 + d[3] * 8 + d[4], d[5] * 8 + d[6]


def transact(kit, txn):
    h = kit.host
    port = txn["port"]
    d = digits(1 if txn["op"] == "lease" else 2, port, txn["watts"], txn["ticket"])
    c = check(d, 21)
    sym = [0, 0]
    for x in [*d, c >> 3, c & 7]:
        sym += divmod(x + 1, 3)
    v = sum(s + 1 << 2 * i for i, s in enumerate(sym))
    h.ctrl(halt=3)
    h.ctrl(restart=3)
    h.write_reg(0x0C, 0xFF)
    h.tx_push(0, [port + 5 | txn["floor"] + 370 + port << 16] + [v & 0xFFFFFFFF, v >> 32] * 3)
    h.start(3)
    while not (st := h.status() >> 16) & 1:
        kit.run(500)
    log = h.read_dmem(LOG, 35)
    r = dict(status=None, amount=None, ticket=None, bids=3, agains=0)
    if log[1] == 0xFFFFFFFF:
        r["status"] = "refused" if st >> 5 & 1 else "silent"
        return r
    r["bids"] = 3 - log[1]
    for k in range(3):
        r["agains"] = k
        a = judge(log[2 + 11 * k:12 + 11 * k], port)
        if a:
            kind, r["amount"], r["ticket"] = a
            r["status"] = {5: "returned", 6: "shut"}.get(kind) or ("taken" if r["amount"] >= txn["floor"] else "left")
            return r
    r["status"] = "garbled"
    return r
