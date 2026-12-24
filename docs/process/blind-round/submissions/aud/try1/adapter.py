IDLE = 1 | 3 << 1
last = 0


def setup(kit):
    global last
    last = 0
    kit.load(0, kit.assemble("trace.pasm"))
    kit.load(1, kit.assemble("feed.pasm"), tx_ring=(0, 64), rx_dest=0)
    kit.host.start(3)
    kit.run(100)


def transact(kit, txn):
    global last
    dest = txn["dest"] & 0xFFFFFFFF
    diff = dest ^ last
    last = dest
    size = 0 if diff < 1 << 4 else 1 if diff < 1 << 8 else 2 if diff < 1 << 16 else 3
    sym = [IDLE, 1 | (8 | size) << 1] + [(dest >> 4 * i & 15) << 1 for i in range(1 << size)]
    sym += [IDLE] * (12 - len(sym))
    kit.host.tx_push(1, [sum(s << 5 * i for i, s in enumerate(sym[k:k + 6])) for k in (0, 6)])
    kit.run(300)                # both words are out after this
    return None
