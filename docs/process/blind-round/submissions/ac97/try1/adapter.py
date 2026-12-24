FIRST = 322     # clocks from the call of start() to the point where the dividers begin to count


def phase(kit, base):
    """Idle until start() puts the engine ticks on the rising edges of BIT_CLK: clock c with floor(256 c / 625) turning odd."""
    rises = {c for c in range(1, 625 * 2 + 1) if (256 * c // 625) & 1 and not (256 * (c - 1) // 625) & 1}
    for wait in range(1250):
        first = kit.cycle - base + wait + FIRST
        ticks = {(first + -(-(1250 * n) // 256)) % 1250 for n in range(1, 257)}
        if ticks == {r % 1250 for r in rises}:
            kit.run(wait)
            return
    raise RuntimeError("no phase")


def setup(kit):
    base = kit.cycle
    kit.load(0, kit.assemble("link.pasm"), tx_ring=(0, 64))
    kit.load(1, kit.assemble("capture.pasm"), rx_ring=(64, 64))
    phase(kit, base)
    kit.host.start(3)
    kit.run(100)


def transact(kit, txn):
    read = txn["op"] == "read"
    bits = [0] * 56                             # positions 0 to 55
    bits[0] = bits[1] = 1                       # valid frame, slot 1
    bits[2] = int(not read)                     # slot 2
    bits[16] = int(read)
    for i in range(7):
        bits[17 + i] = txn["index"] >> (6 - i) & 1
    if not read:
        for i in range(16):
            bits[36 + i] = txn["value"] >> (15 - i) & 1
    v = sum(b << i for i, b in enumerate(bits))
    kit.host.tx_push(0, [v & 0xFFFFFFFF, v >> 32])
    got = kit.drain_rx(1, 2)                    # positions 16 to 47 and 48 to 55 of the frame after the command frame
    return ((got[0] & 0xFFF) << 4 | got[1] >> 4) if read and len(got) == 2 else None
