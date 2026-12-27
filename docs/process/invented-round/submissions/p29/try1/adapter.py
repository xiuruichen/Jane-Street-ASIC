PINS = {"LINE": 7, "READY": 13}
LOG = 64


def setup(kit):
    kit.load(0, kit.assemble("wire.pasm"), tx_ring=(0, 32), rx_dest=1)
    kit.load(1, kit.assemble("brain.pasm"), tx_ring=(LOG, 64), rx_dest=0)
    kit.host.start(1)
    kit.run(100)


def transact(kit, txn):
    h = kit.host
    head, g = txn["head"], txn["gauges"]
    h.ctrl(halt=3)
    h.ctrl(restart=3)
    h.write_reg(0x0C, 0xFF)
    h.tx_push(1, [head << 4 | txn["valves"] << 8])
    h.tx_push(0, [1, txn["limit"] | head << 20, g[0] | g[1] << 16, g[2] | g[3] << 16, 37 * 16 * head])
    h.start(3)
    while not (st := h.status() >> 16 & 3):
        kit.run(300)

    def result(status, kind=None, tag=None, data=(), answer=None):
        return {"status": status, "kind": kind, "tag": tag, "data": list(data), "answer": answer}

    if st & 2:
        return result("broken")
    b = []
    for w in h.read_dmem(LOG + 1, 11):
        if w >> 31:
            break
        b.append(w >> 14 & 255)
    data, check = b[:-2], b[-2] | b[-1] << 8
    if (11000 + sum((37 + 22 * i) * x for i, x in enumerate(data)) + check + 1) & 0xFFFF:
        return result("damaged")
    to, kind, tag, load = data[0] >> 4, data[0] & 15, data[1], data[2:]
    if to != head and to != 15:
        return result("other", kind, tag, load)
    if to == 15 or kind == 3:
        return result("noted", kind, tag, load)
    if kind not in (1, 2):
        code = 1
    elif len(load) != (1, 3)[kind - 1]:
        code = 4
    elif load[0] >= (4, txn["valves"])[kind - 1]:
        code = 2
    else:
        code = 3 if kind == 2 and load[1] | load[2] << 8 > txn["limit"] else 0
    return result("answered", kind, tag, load, code)
