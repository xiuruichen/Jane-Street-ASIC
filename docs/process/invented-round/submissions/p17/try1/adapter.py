PINS = {"SAY": 0, "TICK": 1, "BACK": 2, "RDY": 3, "ASK": 8, "CALL": 9}
LOG = 32
TAIL1 = 0x260                   # words written so far into the ring of engine 1
gates = [0, 0, 0, 0]


def setup(kit):
    gates[:] = [0, 0, 0, 0]
    kit.load(0, kit.assemble("wire.pasm"), tx_ring=(0, 16), rx_dest=1)
    kit.load(1, kit.assemble("brain.pasm"), tx_ring=(LOG, 64), rx_dest=0)
    kit.host.start(1)
    kit.run(100)


def transact(kit, txn):
    h = kit.host
    locks, flow = txn["locks"], txn["flow"]
    h.ctrl(halt=3)
    h.ctrl(restart=3)
    h.write_reg(0x0C, 0xFF)
    after = [v if locks >> i & 1 else 0 for i, v in enumerate(gates)]
    shut = sum((a != b) << i for i, (a, b) in enumerate(zip(gates, after))) << 12 | sum(after)
    h.tx_push(0, [1, sum((v | (locks >> i & 1) << 7) << 8 * i for i, v in enumerate(gates)),
                  locks | shut << 4 | locks << 20, flow] + gates[::-1])
    h.start(3)
    while not (st := h.status() >> 16) & 1:
        kit.run(300)

    count = (h.read_reg(TAIL1) & 0xFFFF) - 8
    n = h.read_dmem(LOG + count, 1)[0] & 0xFFFF
    if n < 22 or st & 32:
        return {"code": 1, "bits": n, "kind": None, "tag": None, "hush": None, "gates": list(gates)}
    bits, at = "", count
    while at > 0:
        k = min(20, at)
        w = h.read_dmem(LOG + at - 1, 1)[0]
        bits = format(w & (1 << k) - 1, f"0{k}b") + bits
        at -= k
    kind, hush, gate, tag = (int(bits[a:b], 2) for a, b in ((0, 3), (3, 4), (4, 6), (6, 10)))
    load = bits[10:]
    new, code = list(gates), 0
    if kind in (0, 3, 5, 6):
        code = 2
    elif kind in (1, 7):
        if load:
            code = 3
        elif kind == 7:
            new = after
    elif kind == 2:
        if len(load) != 8:
            code = 3
        else:
            step = int(load, 2)
            v = gates[gate] + step - (step >> 7 << 8)
            if not 0 <= v <= 100:
                code = 4
            elif locks >> gate & 1:
                code = 5
            else:
                new[gate] = v
    else:
        mask = int(load[:4], 2) if len(load) >= 4 else 0
        if len(load) < 4 or len(load) != 4 + 8 * bin(mask).count("1"):
            code = 3
        else:
            amounts = [int(load[i:i + 8], 2) for i in range(4, len(load), 8)]
            if not mask or max(amounts) > 100:
                code = 4
            elif mask & locks:
                code = 5
            else:
                for g in range(4):
                    if mask >> g & 1:
                        new[g] = amounts.pop(0)
    if not code:
        gates[:] = new
    return {"code": code, "bits": n, "kind": kind, "tag": tag, "hush": hush, "gates": list(gates)}
