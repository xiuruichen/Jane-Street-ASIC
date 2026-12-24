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
    op = txn["op"]
    if op == "write":
        frame(kit, txn["word"], 16)
        return None
    if op == "status":
        return frame(kit, 0x0000, 16) & 0xFFFF
    return frame(kit, 0xB000, 16) & 0xFF
