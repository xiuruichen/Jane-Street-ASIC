from dataclasses import replace
from lyrebird.crc import CrcConfig

PINS = dict(PA=0, PB=1, NOD=8, GRIP=13, NUDGE=14)
LOG = 64
state = dict(tag=9)


def check(data, r):
    """12-bit check of the bytes, starting from r."""
    for v in data:
        for i in range(8):
            f = r >> 11 ^ v >> i & 1
            r = r << 1 & 0xFFF ^ (0x5B9 if f else 0)
    return r


def zeros(r, n):
    """The register after n zero bits: what a start value r adds to the check of an n bit message."""
    for _ in range(n):
        r = r << 1 & 0xFFF ^ (0x5B9 if r >> 11 else 0)
    return r


def setup(kit):
    state["tag"] = 9
    kit.load(0, kit.assemble("wire.pasm"), tx_ring=(0, 64), rx_dest=1)
    brain = kit.assemble("brain.pasm")
    crc = CrcConfig(width=12, poly=0x5B9, init=0, refin=False, refout=False, xorout=0, residue=0)
    kit.load(1, replace(brain, config=replace(brain.config, crc_a=crc)), tx_ring=(LOG, 256))
    kit.host.start(1)
    kit.run(100)


def transact(kit, txn):
    h = kit.host
    h.ctrl(halt=3)
    h.ctrl(restart=3)
    h.write_reg(0x0C, 0xFF)
    tag, kind = state["tag"], txn["kind"]
    state["tag"] = tag + 1 & 15
    if kind == "dose":
        code, args, size = 6, [txn["channel"], txn["volume"] & 255, txn["volume"] >> 8], 2
    elif kind == "sense":
        code, args, size = 9, [txn["channel"]], 4
    elif kind == "label":
        code, args, size = 3, [ord(c) for c in txn["text"]], 0
    else:
        code, args, size = 12, [txn["start"], txn["count"]], txn["count"]
    pairs = 4 * (size + 2) + 6
    queue = []
    for a in range(4):
        order = [tag << 4 | code, a << 4 | len(args)] + args
        c = check(order, 0x6D2)
        steps = [v >> i & 3 for v in order for i in (0, 2, 4, 6)]
        steps += [(c >> i & 1) << 1 | c >> i + 1 & 1 for i in (10, 8, 6, 4, 2, 0)]
        level, words = 0, []
        for i, p in enumerate(steps):
            level = level + p & 3
            if i % 14 == 0:
                words.append(0)
            words[-1] |= level << 2 * (i % 14)
        queue += [1 << 31 | len(steps) // 2 - 1] + words
        queue += [pairs // 2 - 1, zeros(c, 2 * pairs) << 19 | tag << 3 | 4 | a]
    h.tx_push(0, queue + [1 << 31])
    h.start(3)
    while not (h.status() >> 16) & 1:
        kit.run(500)
    lost = dict(result="lost", tries=4, note=None, data=None)
    n = h.read_reg(0x260) & 0xFFFF
    end = h.read_dmem(LOG + n - 1, 1)[0]
    if end != 2:
        return lost
    log = h.read_dmem(LOG + n - 2 - pairs, pairs + 1)
    param, last, bits = log.pop(), 0, 0
    for i, v in enumerate(log):
        level = v >> 30
        bits |= (level - last & 3) << 2 * i
        last = level
    data = [bits >> 8 * i & 255 for i in range(size + 2)]
    answer = param >> 19
    c = sum((bits >> 8 * (size + 2) + i & 1) << 11 - i for i in range(12))
    good = zeros(check(data, 0) ^ c, 12) == answer
    status, note = data[0], data[1]
    if not good or status & 15 != tag or status >> 4 not in (5, 9):
        return lost
    out = dict(result="done", tries=(param & 3) + 1, note=note, data=None)
    if status >> 4 == 9:
        out["result"] = "denied"
        return out
    data = data[2:]
    if kind == "dose":
        out["data"] = data[0] | data[1] << 8
    elif kind == "sense":
        t = data[0] | data[1] << 8
        out["data"] = [t - (t >> 15 << 16), data[2] | data[3] << 8]
    elif kind == "log":
        out["data"] = data
    return out
