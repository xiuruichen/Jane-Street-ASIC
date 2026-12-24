WRITE, READ = 0x4A, 0x4B


def setup(kit):
    kit.load(0, kit.assemble("i2c.pasm"), tx_ring=(0, 32), rx_ring=(32, 32))
    kit.host.start(1)
    kit.run(300)


def sent(byte, start=0):
    return start << 31 | (byte ^ 0xFF) << 23            # 0 bits pull low, the acknowledge bit is released


def transact(kit, txn):
    words = []
    if txn["op"] != "read":
        words += [sent(WRITE, 1)] + [sent(b) for b in txn["data"]]
    n = 0 if txn["op"] == "write" else txn["length"]
    if n:
        words += [sent(READ, 1)] + [1 << 22] * (n - 1) + [0]    # acknowledge every byte but the last
    words[-1] |= 1 << 21                                        # STOP
    kit.host.tx_push(0, words)
    got = kit.drain_rx(0, len(words) + 1)[:-1]
    return [w >> 1 & 0xFF for w in got[len(got) - n:]] if n else None
