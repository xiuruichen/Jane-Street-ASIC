PINS = {"A": 0, "B": 1, "STEP": 8, "ECHO": 13, "READY": 14}
LOG = 64
KINDS = ["LOOK", "DRAW", "TELL"]


def setup(kit):
    kit.load(0, kit.assemble("wire.pasm"), tx_ring=(0, 64), rx_dest=1)
    kit.load(1, kit.assemble("brain.pasm"), tx_ring=(LOG, 64), rx_dest=0)
    kit.host.start(1)
    kit.run(100)


def pack(v):
    return sum((v // 3 ** i % 3 + 1) << 2 * i for i in range(5))


def transact(kit, txn):
    h = kit.host
    h.ctrl(halt=3)
    h.ctrl(restart=3)
    h.write_reg(0x0C, 0xFF)
    free = [max(0, s - txn["reserve"]) for s in txn["stock"]]
    words = [0]
    for kind in (2, 1, 0):                      # raw levels 0, 1, 2 stand for the digits 2, 1, 0
        for slot in (2, 1, 0):
            if kind == 2:
                words.append(0x400)
            elif kind == 1:
                words.append(0x800 | (0 if free[slot] else 0x1000) | pack(free[slot]))
            else:
                words.append(pack(txn["stock"][slot]))
    h.start(2)
    h.tx_push(0, words)
    h.start(1)
    while not h.status() >> 16 & 1:
        kit.run(300)
    d = [2 - (w & 3) for w in h.read_dmem(LOG, 7)]
    kind, slot = d[:2]
    number = sum(x * 3 ** i for i, x in enumerate(d[2:]))
    verdict = value = None
    if kind == 0:
        value = txn["stock"][slot]
        verdict = 0 if value > number else 1 if value == number else 2
    elif kind == 1:
        verdict, value = (0, number) if number <= free[slot] else (1 if free[slot] else 2, free[slot])
    return {"kind": KINDS[kind], "slot": slot, "number": number, "verdict": verdict, "value": value}
