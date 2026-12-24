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
    if txn["op"] == "read_pio":
        a = txn["address"]
        return message(kit, [0xF0, a & 255, a >> 8], txn["length"])
    v = txn["value"] & 255
    return message(kit, [0x5A, v, v ^ 0xFF], 1)[0]
