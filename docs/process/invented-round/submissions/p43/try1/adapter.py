PINS = {"CK": 2, "L0": 0, "L1": 1, "RDY": 13, "ERR": 14}
E1TX, E0TX = 0, 64          # DMEM: E1's queue is also the log of the received bytes


def setup(kit):
    kit.load(0, kit.assemble("head.pasm"), tx_ring=(E0TX, 64), rx_dest=1)
    kit.load(1, kit.assemble("brain.pasm"), tx_ring=(E1TX, 64), rx_dest=0)


def transact(kit, txn):
    h = kit.host
    h.ctrl(halt=3)
    h.ctrl(restart=3)
    h.write_reg(0x0C, 0xFF)
    h.tx_push(1, [txn["unit"]])
    h.tx_push(0, [txn["open"], txn["stock"], *txn["gauges"]])
    h.start(3)
    while not (st := h.status() >> 16) & 1:
        kit.run(500)
    n = h.read_reg(0x200 + 0x60) - 1        # words that E0 passed on
    if st & 2:
        return {"event": "cut", "tag": None, "data": [n]}
    if st & 4:
        return {"event": "garbled", "tag": None, "data": []}
    b = h.read_dmem(E1TX + 1, 12)
    unit, kind, tag, cnt = b[0] >> 4, b[0] & 15, b[1] >> 4, b[1] & 15
    load = b[2:2 + cnt]

    def out(event, tag, data):
        return {"event": event, "tag": tag, "data": data}
    if unit == 15:
        return out("notice", tag, load)
    if unit != txn["unit"]:
        return out("foreign", None, [])
    if kind == 1:
        amount = load[1] | load[2] << 8
        if not txn["open"] >> load[0] & 1:
            return out("refused", tag, [1])
        if amount > txn["stock"]:
            return out("refused", tag, [2])
        return out("dose", tag, [load[0], amount, txn["stock"] - amount])
    if kind == 2:
        return out("gauge", tag, [load[0]])
    if kind == 6:
        return out("label", tag, load)
    return out("refused", tag, [3])
