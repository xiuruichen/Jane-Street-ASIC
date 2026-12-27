PINS = dict(TOE=0, YA=1, YB=2, SLIP=3, RDY=4, HEEL=8, XA=9, XB=10)
POS = [0, 1, 3, 2]                      # XA | XB << 1 -> position


def setup(kit):
    kit.load(0, kit.assemble("wire.pasm"), tx_ring=(0, 64), rx_dest=1)
    kit.load(1, kit.assemble("brain.pasm"), tx_ring=(64, 64), rx_dest=0)
    kit.host.start(1)
    kit.run(100)


def transact(kit, txn):
    h = kit.host
    h.ctrl(halt=3)
    h.ctrl(restart=3)
    h.write_reg(0x0C, 0xFF)
    words, info = [0], []
    for w, stock in enumerate(txn["stock"]):
        free, sealed = max(0, stock - txn["floor"]), txn["sealed"] >> w & 1
        short = (3, 0) if sealed else (1, free) if free else (2, 0)
        gauge = 3 if sealed else 0 if free else 2
        info.append((-1 if sealed else free, short, gauge))
        words.append((0 if sealed else free + 1) | stock << 16 | txn["warmth"] << 24)
        words.append(short[0] | txn["warmth"] << 2 | short[1] << 4 | stock - short[1] << 12
                     | (gauge | txn["warmth"] << 2 | stock << 4) << 20)
    h.tx_push(0, words)
    h.start(3)
    while not (h.status() >> 16) & 1:
        kit.run(300)
    log = h.read_dmem(64, h.read_reg(0x260) & 0xFFFF)
    if log[-1] == 19:
        return dict(end="balked")
    d, old, need = [], 0, 2
    for x in log[:-1]:
        new = POS[x >> 1 & 3]
        d.append((new - old - 1) % 4)
        old = new
        if len(d) == 2:
            need = [2, 6, 6 + 4 * d[1]][d[0]]
        if len(d) == need:
            break
    else:
        return dict(end="lapsed", heard=len(d))
    num = lambda i: d[i] | d[i + 1] << 2 | d[i + 2] << 4 | d[i + 3] << 6
    if d[0] == 2:
        return dict(end="stored", kind=2, stamp=[num(i) for i in range(2, need, 4)])
    if log[-1] == 18:
        return dict(end="unheard", kind=d[0], followed=len(log) - need - 9)
    limit, short, gauge = info[d[1]]
    if d[0] == 0:
        return dict(end="answered", kind=0, well=d[1], verdict=gauge)
    amount = num(2)
    v, g = (0, amount) if amount <= limit else short
    return dict(end="answered", kind=1, well=d[1], amount=amount, verdict=v, granted=g)
