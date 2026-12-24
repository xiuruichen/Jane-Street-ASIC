def frame(kit, bits, n):
    """One frame of n bits, most significant first. Returns the n bits received."""
    kit.host.tx_push(0, n - 1 << 27 | bits << 27 - n)
    got = kit.drain_rx(0, 1)
    return got[0] if got else 0


def setup(kit):
    kit.load(0, kit.assemble("spi.pasm"), tx_ring=(0, 16), rx_ring=(16, 16))
    kit.host.start(1)
    kit.run(200)


def transact(kit, txn):
    kind, size = txn["op"].split("_")
    write = int(kind == "write")
    a, v = txn["address"], txn.get("value", 0) if write else 0
    if size == "short":
        got = frame(kit, a << 9 | write << 8 | v, 16)
    else:
        got = frame(kit, 1 << 23 | a << 13 | write << 12 | v, 24)
    return None if write else got & 0xFF
