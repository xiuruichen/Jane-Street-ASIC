def setup(kit):
    kit.load(0, kit.assemble("sda2506.pasm"), tx_ring=(0, 16), rx_ring=(16, 16))
    kit.host.start(1)
    kit.run(600)


def transact(kit, txn):
    op, a = txn["op"], txn["index"] & 0x7F
    if op == "read":
        n, bits, second = 8, a, 0
    elif op == "erase":
        n, bits, second = 8, a | 0x80, 0
    else:
        n, bits, second = 16, txn["value"] & 0xFF | (a | 0x80) << 8, 1
    kit.host.tx_push(0, n - 1 | int(op == "read") << 5 | (bits | second << n) << 6)
    got = kit.drain_rx(0, 1, limit=3_000_000)
    return got[0] >> 24 if op == "read" and got else None
