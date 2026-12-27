PINS = dict(DA=1, DB=2, PA=8, PB=9, HAIL=10, RDY=13, BEAT=14)


def setup(kit):
    kit.load(0, kit.assemble("clock.pasm"), tx_ring=(0, 64), rx_dest=1)
    kit.load(1, kit.assemble("desk.pasm"), tx_ring=(64, 64), rx_ring=(192, 16))
    kit.host.start(2)
    kit.host.start(1)
    kit.run(100)


def transact(kit, txn):
    h = kit.host
    h.ctrl(halt=3)
    h.ctrl(restart=3)
    h.write_reg(0x0C, 0xFF)
    rails, floor, cap = txn["headroom"], txn["floor"], txn["cap"]
    words = [0]
    words += [max(0, x - floor) | x << 16 for x in rails]
    words += [cap - x | cap << 16 for x in rails]
    words += [x | 1 << 12 for x in rails + rails[:3]]
    h.tx_push(0, words)
    h.start(3)
    while not (h.status() >> 16) & 1:
        kit.run(300)
    log = h.read_dmem(64, 5)
    head = log[0] >> 26
    kind, rail, mode = head & 3, head >> 2 & 3, head >> 4
    have, amount = rails[rail], log[1] >> 20
    if kind == 1:
        return dict(kind="PROBE", rail=rail, count=mode + 1)
    if kind == 2:
        data = [b for w in log[1:mode + 2] for b in (w >> 16 & 255, w >> 24)]
        return dict(kind="NOTE", rail=rail, data=data)
    if kind == 3:
        ok = have + amount <= cap
        return dict(kind="YIELD", rail=rail, mode=mode, amount=amount, lead=2 if ok else 1, left=have + amount if ok else cap)
    v = max(0, have - floor)
    if amount <= v:
        lead, grant = 2, amount
    elif mode in (1, 3) and v:
        lead, grant = 1, v
    elif mode == 2 and 0 < amount // 2 <= v:
        lead, grant = 1, amount // 2
    else:
        lead, grant = 0, 0
    return dict(kind="ASK", rail=rail, mode=mode, amount=amount, lead=lead, grant=grant, left=have if mode == 3 else have - grant)
