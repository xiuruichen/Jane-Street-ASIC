PINS = {"LINE": 7}
LOG = 16
MSG = 15                        # words in the ring of engine 1 for one message of the hub
PAIR = {6: 0, 4: 1, 5: 2, 3: 3}


def check(b):
    n = [x >> s & 15 for x in b for s in (4, 0)]
    c = 0xFF0F
    for r, v in enumerate(n):
        for i in range(4):
            if v >> i & 1:
                c ^= 1 << 8 + r | 1 << 4 + (i - r) % 4 | 1 << (i + r) % 4
    return c


def setup(kit):
    kit.load(0, kit.assemble("wire.pasm"), tx_ring=(0, 16), rx_dest=1)
    kit.load(1, kit.assemble("brain.pasm"), tx_ring=(LOG, 64), rx_dest=0)
    kit.host.start(1)
    kit.run(100)


def message(h, k):
    """The four bytes of the k-th message of the hub, None if it is damaged."""
    w = h.read_dmem(LOG + MSG * k, MSG)
    v = 0
    for x in w[:8] + w[11:]:
        for s in (26, 29):
            t = x >> s & 7
            if t not in PAIR:
                return None
            v = v << 2 | PAIR[t]
    b = list((v >> 16).to_bytes(4, "big"))
    return b if check(b) == v & 0xFFFF else None


def transact(kit, txn):
    h = kit.host
    tag, load = txn["tag"], txn["load"]
    ask = [0x10 | tag, load, txn["want"], txn["hold"]]
    h.ctrl(halt=3)
    h.ctrl(restart=3)
    h.write_reg(0x0C, 0xFF)
    h.tx_push(0, [int.from_bytes(bytes(ask), "big")])
    h.start(3)
    h.tx_push(0, [check(ask), 256 - txn["floor"] | 255 - txn["limit"] << 8 | load << 16 | tag << 24])
    while not (h.status() >> 16) & 1:
        kit.run(300)

    res = dict(result="silent", again=0, power=None, price=None, meter=None, reason=None, retry=None)
    ticket = None
    heard = (h.read_reg(0x260) & 0xFFFF) // MSG
    for k in range(heard):
        b = message(h, k)
        if b is None:
            if res["again"]:
                res["result"] = "damaged"
                break
            res["again"] = 1
            continue
        res["result"] = "foreign"
        kind = b[0] >> 4
        if b[0] & 15 != tag:
            break
        if ticket is not None:
            if kind == 13 and b[1] == ticket:
                res["result"], res["meter"] = "sealed", b[2] | b[3] << 8
            break
        if kind == 11:
            res["result"], res["reason"], res["retry"] = "denied", b[1], b[2] | b[3] << 8
        if kind != 8:
            break
        res["power"], res["price"], ticket = b[1:]
        if b[1] < txn["floor"] or b[2] > txn["limit"]:
            res["result"] = "dropped"
            break
        res["result"] = "silent"
    return res
