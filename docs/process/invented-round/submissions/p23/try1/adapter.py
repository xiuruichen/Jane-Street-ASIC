PINS = dict(UP=0, BAY=1, DOWN=8)


def digits(v, n):
    return [v >> 3 * i & 7 for i in range(n - 1, -1, -1)]


def word(d):
    return sum(v << 3 * i for i, v in enumerate(d)) | 1 << 3 * len(d)


def setup(kit):
    kit.load(0, kit.assemble("send.pasm"), tx_ring=(0, 64), rx_dest=1)
    kit.load(1, kit.assemble("recv.pasm"), tx_ring=(64, 64), rx_dest=0)
    kit.host.start(1)
    kit.run(100)


def transact(kit, txn):
    h = kit.host
    h.ctrl(halt=3)
    h.ctrl(restart=3)
    h.write_reg(0x0C, 0xFF)
    ask = [1] + digits(txn["slot"], 2) + digits(txn["edition"], 3) + [len(txn["portions"]) - 1]
    a, b, c = 5, 2, 7
    for d in ask:
        n = b + 3 * d + 1 & 7
        b = c ^ n
        a, c = n, a + b & 7
    record = [word(digits(p, 3)) for p in txn["portions"]] + [txn["edition"]]
    h.tx_push(1, [txn["edition"]] + record * 4)
    h.tx_push(0, [word(ask + [a, b, c]), 0])
    h.start(3)
    while not (h.status() >> 16) & 1:
        kit.run(300)
    log = h.read_dmem(2, (h.read_reg(0x160) & 0xFFFF) - 2)
    if len(log) == 1:
        return dict(outcome="held", value=log[0], pulls=[])
    pulls = []
    while log[0] != 11:
        offset, count = log[0] >> 3 & 7, log[0] >> 6 & 7
        pulls.append(8 * offset + count)
        log = log[count + 3:]
    s = log[1]
    seal = (s & 7) << 6 | s & 56 | s >> 6 & 7
    return dict(outcome="kept", value=seal ^ txn["edition"], pulls=pulls)
