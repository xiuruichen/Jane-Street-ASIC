PINS = {"GOT": 0, "LA": 1, "LB": 2, "LC": 3, "OPEN": 13, "STEP": 14, "DEAL": 15}
LOG = 64
DIBIT = {12: 0, 10: 1, 6: 2, 8: 3}          # lane levels, times 2


def setup(kit):
    kit.load(0, kit.assemble("wire.pasm"), tx_ring=(0, 32), rx_dest=1)
    kit.load(1, kit.assemble("brain.pasm"), tx_ring=(LOG, 64), rx_dest=0)
    kit.host.start(1)
    kit.run(100)


def parity(body, n):
    p = [0, 0, 0, 1]
    for j in range(2 * n):
        b = body >> j & 1
        p[j % 3] ^= b
        p[3] ^= b & j // 3
    return sum(b << i for i, b in enumerate(p))


def close(body, n, then):
    return body | parity(body, n) << 2 * n | then << 2 * n + 4


def table(g):
    """How the parity of a QUOTE changes when it becomes a TAKE of the same amount."""
    return parity(1 | g << 14, 9) ^ parity(2, 7)


def transact(kit, txn):
    h = kit.host
    h.ctrl(halt=3)
    h.ctrl(restart=3)
    h.write_reg(0x0C, 0xFF)
    h.start(2)
    h.tx_push(0, [close(1 | txn["bay"] << 2 | txn["want"] << 8, 10, 1),
                  txn["grade"] | txn["least"] << 18,
                  close(2 | txn["want"] << 2, 7, 2),
                  sum(table(g) << 4 * g for g in range(8)),
                  sum(table(g + 8) << 4 * g for g in range(8))])
    h.start(1)
    while not h.status() >> 16 & 1:
        kit.run(300)
    log = h.read_dmem(LOG, h.read_reg(0x200 + 0x60))

    def field(at, n):
        return sum(DIBIT[log[at + i] & 15] << 2 * i for i in range(n))

    if field(1, 1) == 2:
        return {"result": "shut", "wait": field(2, 4)}
    offer, grade = field(2, 6), field(8, 2)
    out = {"offer": offer, "grade": grade}
    reason = (offer < txn["least"]) + 2 * (grade < txn["grade"])
    if reason:
        return {"result": "passed", "reason": reason, **out}
    return {"result": "taken", "amount": min(txn["want"], offer), **out, "lot": field(19, 8), "left": field(27, 6)}
