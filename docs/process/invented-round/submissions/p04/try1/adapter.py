PINS = {"LINE": 0}
LOG, E0TX = 0, 32


def setup(kit):
    kit.load(0, kit.assemble("wire.pasm"), tx_ring=(E0TX, 16), rx_dest=1)
    kit.load(1, kit.assemble("brain.pasm"), tx_ring=(LOG, 32), rx_dest=0)


def flag(kit, n):
    while not kit.host.status() >> 16 + n & 1:
        kit.run(300)


def transact(kit, txn):
    h = kit.host
    want, least = txn["want"], txn["least"]
    data = [0x15, txn["bay"], txn["job"] & 255, txn["job"] >> 8, want & 255, want >> 8]
    p, q = 0x5A, 0xC3
    for x in data:
        v = p + x & 255
        p = (v << 3 | v >> 5) & 255
        q = ((q ^ p) * 5 + 1) & 255
    data += [p, q]
    h.ctrl(halt=3)
    h.ctrl(restart=3)
    h.write_reg(0x0C, 0xFF)
    h.tx_push(0, [data[i] | data[i + 1] << 8 | (i < 6) << 16 for i in (0, 2, 4, 6)])
    h.tx_push(1, [least, want])
    h.start(3)
    flag(kit, 2)
    h.write_reg(0x0C, 0x0C)                             # long before the next message ends
    w = h.read_dmem(LOG + 6, 1)[0]
    head, offer = w & 255, w >> 16
    if head == 0x41:
        return {"result": "barred", "reason": w >> 8 & 255}
    if head == 0x33 and offer < least:
        flag(kit, 3)
        return {"result": "declined", "offer": offer}
    flag(kit, 2)
    a, b = h.read_dmem(LOG + 11, 2)
    return {"result": "full" if head == 0x21 else "part", "amount": want if head == 0x21 else offer,
            "left": a >> 8 & 0xFFFF, "serial": a >> 24 | (b >> 8 & 255) << 8}
