from dataclasses import replace
from lyrebird.crc import CrcConfig

PINS = dict(B0=0, B1=1, B2=2, A0=8, A1=9, A2=10, RDY=13)
RING = 128


def setup(kit):
    kit.load(0, kit.assemble("wire.pasm"), tx_ring=(0, 64), rx_dest=1)
    brain = kit.assemble("brain.pasm")
    a = CrcConfig(width=8, poly=1, init=0, refin=False, refout=False, xorout=0, residue=0)
    b = CrcConfig(width=4, poly=1, init=0, refin=False, refout=False, xorout=0xF, residue=0xF)
    kit.load(1, replace(brain, config=replace(brain.config, crc_a=a, crc_b=b)), tx_ring=(64, RING), rx_dest=0)
    kit.host.start(1)
    kit.run(100)


def transact(kit, txn):
    h = kit.host
    h.ctrl(halt=3)
    h.ctrl(restart=3)
    h.write_reg(0x0C, 0xFF)
    cap, levels = txn["cap"], txn["levels"]
    words = [0]
    for v in levels:
        words += [cap << 16 | v, min(cap, v) << 16 | 0x88]
    h.tx_push(0, words + [txn["state"] << 18 | 0x70] + [v << 16 | 0x80 for v in levels])
    h.start(3)
    while not (h.status() >> 16) & 1:
        kit.run(500)
    return judge(symbols(h), cap, levels)


def symbols(h):
    """Advances - 1 of the request up to the first CLOSE (6) or the cut (7)."""
    n = h.read_reg(0x260) & 0xFFFF
    if n <= RING:
        s = []
        for w in h.read_dmem(64, min(n, 56)):
            s.append(w >> 29)
            if s[-1] >= 6:
                return s
    # too long for a request: a fault, after it came two words of the host, 8 digits and FENCE of the reply
    return [h.read_dmem(64 + (n - 12) % RING, 1)[0] >> 29]


def judge(s, cap, levels):
    fault = lambda n: dict(result="fault", reason=n)
    if s[-1] == 7:
        return fault(1)
    d, c = s[1:-8], s[-7:-1]
    if len(s) < 13 or s[0] != 5 or s[-8] != 4 or len(d) % 4 or len(d) > 40 or max(d + c) > 3:
        return fault(2)
    m = [d[i] << 6 | d[i + 1] << 4 | d[i + 2] << 2 | d[i + 3] for i in range(0, len(d), 4)]
    D, R = 0, 15
    for i, b in enumerate(m):
        D ^= (b << 8 | b) >> 3 * i % 8 & 255
        R ^= (bin(b).count("1") & 1) << i % 4
    if c != [(D << 4 | R) >> k & 3 for k in (10, 8, 6, 4, 2, 0)]:
        return fault(3)
    kind, well, tag, n = m[0] >> 5, m[0] >> 3 & 3, m[0] & 7, len(m)
    if not 1 <= kind <= 4:
        return fault(4)
    if kind == 1:
        return fault(5) if n != 1 or well else dict(result="survey", tag=tag)
    if kind == 2:
        return fault(5) if n != 1 else dict(result="gauge", tag=tag, well=well)
    if kind == 4:
        return fault(5) if not 2 <= n <= 9 else dict(result="label", tag=tag, well=well, text=m[1:])
    amount = m[1] << 8 | m[2] if n == 4 else 0
    if not amount or not m[3]:
        return fault(5)
    out = dict(tag=tag, well=well, amount=amount, rate=m[3])
    if amount > cap or amount > levels[well]:
        return dict(result="refused", reason=6 if amount > cap else 7, **out)
    return dict(result="dose", **out)
