PINS = dict(TELL=0, BEAT=1, ORD=13, CALL=14)


def groups(i):
    r = i // 5
    return 1 << (i + 2 * r) % 5 | 1 << 5 + r % 3


def mask(i):
    """What a one in bit i of the answer changes in Y."""
    if i >= 24:
        return 1 << i - 24
    if i >= 8:
        return groups(i) | 1 << 39 - i
    return groups(i) | 1 << 15 - i


MASKS = [mask(j // 2 if j % 2 == 0 else 31 - j // 2) for j in range(32)]


def order(txn, k):
    """The 40 half beats in time order, two words of 20 bits, first one lowest."""
    v = txn["kind"] << 30 | k << 28 | txn["head"] << 24 | txn["amount"] << 10 | txn["rate"]
    bits = [v >> 31 - i & 1 for i in range(32)]
    c = 0xE0
    for i, b in enumerate(bits):
        c ^= groups(i) * b
    bits += [c >> i & 1 for i in range(8)]
    t = [bits[j // 2 if j % 2 == 0 else 39 - j // 2] for j in range(40)]
    return [sum(b << i for i, b in enumerate(t[n:n + 20])) for n in (0, 20)]


def setup(kit):
    kit.load(0, kit.assemble("head.pasm"), tx_ring=(0, 128), rx_ring=(128, 16))
    kit.host.start(1)
    kit.run(100)


def transact(kit, txn):
    h = kit.host
    h.ctrl(halt=1)
    h.ctrl(restart=1)
    h.write_reg(0x0C, 0xFF)
    floor = 0 if txn["kind"] == 3 else txn["floor"]
    words = []
    for k in range(3):
        words += [0xE0 | k << 12 | txn["head"] << 8] + order(txn, k) + MASKS + [floor | (k == 2) << 16]
    h.tx_push(0, words)
    h.start(1)
    while not (h.status() >> 16) & 1:
        kit.run(300)
    log = h.rx_pop(0, h.read_reg(0x188))
    n, w = len(log), log[-1]
    verdict, value = w >> 14 & 3, w >> 16
    if w & 0x3FFF == 0 and verdict == 3:
        return dict(result="refused", tries=n, value=value)
    if w & 0x3FFF == 0 and verdict == 0:
        return dict(result="sealed" if value >= floor else "low", tries=n, value=value)
    return dict(result="failed", tries=3, value=None)
