def message(kit, send, nread):
    """Reset, Skip ROM, the bytes of ``send``, then ``nread`` bytes read. Returns those bytes."""
    data = [0xCC] + send + [0xFF] * nread
    words, sizes = [1], []
    for i in range(0, len(data), 3):
        part = data[i:i + 3]
        sizes.append(len(part))
        words.append(8 * len(part) - 1 << 1 | int.from_bytes(bytes(part), "little") << 6)
    kit.host.tx_push(0, words)
    got = kit.drain_rx(0, len(words), limit=4_000_000)
    out = []
    for w, n in zip(got[1:], sizes):
        out += (w >> (32 - 8 * n)).to_bytes(n, "little")
    return out[len(data) - nread:]


def setup(kit):
    kit.load(0, kit.assemble("onewire.pasm"), tx_ring=(0, 64), rx_ring=(64, 64))
    kit.host.start(1)
    kit.run(600)


def transact(kit, txn):
    op, a = txn["op"], txn.get("address", 0)
    ta = [a & 255, a >> 8]
    if op == "read_mem":
        return message(kit, [0xF0] + ta, txn["length"])
    if op == "write_scratch":
        lo, hi = message(kit, [0x0F] + ta + list(txn["data"]), 2)
        return lo | hi << 8
    if op == "read_scratch":
        return message(kit, [0xAA], 11)
    message(kit, [0x55] + ta + [0x1F], 0)
    kit.run(5200 * 60)          # copy time, bus released
    return None
