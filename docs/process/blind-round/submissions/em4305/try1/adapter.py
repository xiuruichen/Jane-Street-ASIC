def par(bits):
    return sum(bits) & 1


def field(value):
    rows = [[value >> (8 * b + j) & 1 for j in range(8)] for b in range(4)]
    out = [x for r in rows for x in r + [par(r)]]
    return out + [par([r[j] for r in rows]) for j in range(8)] + [0]


def setup(kit):
    kit.load(0, kit.assemble("em4305.pasm"), tx_ring=(0, 64), rx_ring=(64, 64))
    kit.host.start(1)
    kit.run(1500)


def transact(kit, txn):
    read = txn["op"] == "read"
    addr = [txn["index"] >> i & 1 for i in range(4)] + [0, 0]
    bits = [0] + ([1, 0, 0, 1] if read else [0, 1, 0, 1]) + addr + [par(addr)]
    if not read:
        bits += field(txn["value"])
    stream = int(read) | len(bits) - 1 << 1 | sum((1 - b) << i for i, b in enumerate(bits)) << 7
    n = (7 + len(bits) + 31) // 32
    kit.host.tx_push(0, [stream >> (32 * i) & 0xFFFFFFFF for i in range(n)])
    got = kit.drain_rx(0, 2 if read else 1, limit=4_000_000)
    if not read:
        return None
    if len(got) < 2:
        return 0
    answer = got[0] | (got[1] >> 12) << 32          # answer bits 1 to 52
    data = answer >> 7                              # after the OK pattern
    return sum((data >> (9 * b) & 0xFF) << (8 * b) for b in range(4))
