PINS = dict(LINE=0, RDY=13)


def setup(kit):
    kit.load(0, kit.assemble("wire.pasm"), tx_ring=(0, 64), rx_dest=1)
    kit.load(1, kit.assemble("brain.pasm"), tx_ring=(64, 128), rx_ring=(192, 16))
    kit.host.start(1)
    kit.run(100)


def transact(kit, txn):
    h = kit.host
    h.ctrl(halt=3)
    h.ctrl(restart=3)
    h.write_reg(0x0C, 0xFF)
    page = list(txn["page"]) + [0] * 8
    words = [0, 0x19 | txn["stock"] << 8 | txn["grade"] << 24, txn["stock"] << 8]
    for f in range(8):
        words += [int.from_bytes(bytes(page[f:f + 4]), "little"), int.from_bytes(bytes(page[f + 4:f + 8]), "little")]
    h.tx_push(0, words)
    h.start(3)
    while not (h.status() >> 16) & 1:
        kit.run(300)
    n = h.read_reg(0x260) & 0xFFFF
    return result(h.read_dmem(64, min(n, 40)), txn["stock"])


def result(log, stock):
    d, b = [], []
    for x in log:
        if x > 3:
            return dict(result="fault", tag=None, value=2 if x == 4 else 3)
        d.append(x)
        if len(d) % 4 == 0:
            b.append(d[-4] | d[-3] << 2 | d[-2] << 4 | d[-1] << 6)
            if len(b) == (b[0] >> 3 & 7) + 2:
                break
    t = 90
    for x in b[:-1]:
        t = (3 * t + x) % 256
    if b[-1] != 255 - t:
        return dict(result="fault", tag=None, value=1)
    kind, n, tag, p = b[0] & 7, b[0] >> 3 & 7, b[0] >> 6, b[1:-1]
    refused = lambda r: dict(result="refused", tag=tag, value=r)
    if kind in (0, 6, 7):
        return refused(1)
    if n != [0, 0, 2, 2, n or 1, 1][kind]:
        return refused(2)
    if kind == 1:
        return dict(result="status", tag=tag, value=None)
    if kind == 2:
        a = p[0] | p[1] << 8
        return refused(3) if not a else refused(4) if a > stock else dict(result="grant", tag=tag, value=a)
    if kind == 3:
        return refused(3) if not 1 <= p[1] <= 7 or sum(p) > 8 else dict(result="data", tag=tag, value=p)
    if kind == 4:
        return dict(result="label", tag=tag, value=p)
    return dict(result="shout", tag=tag, value=p[0])
