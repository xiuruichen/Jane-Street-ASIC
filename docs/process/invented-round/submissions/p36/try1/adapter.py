PINS = {"SA": 8, "SB": 9, "CK": 10, "RDY": 13}
POSITION = {0: 0, 1: 1, 3: 2, 2: 3}          # levels SA + 2 * SB


def setup(kit):
    kit.load(0, kit.assemble("strand.pasm"), tx_ring=(0, 16), rx_ring=(32, 64))
    kit.host.start(1)
    kit.run(100)


def number(digits):
    v = 0
    for d in digits:
        v = 3 * v + d
    return v


def decode(pairs, station):
    damaged = {"result": "damaged", "symbols": len(pairs)}
    steps, old = [], 0
    for p in pairs:
        steps.append((POSITION[p] - old) % 4)
        old = POSITION[p]
    d = [s - 1 for s in steps[1:-1]]
    if len(steps) < 24 or steps[0] or steps[-1] or -1 in d:
        return damaged
    kind, n, to, serial = number(d[0:2]), number(d[2:4]), number(d[4:7]), number(d[7:10])
    if len(steps) != 24 + 6 * n:
        return damaged
    values = [number(d[i:i + 6]) for i in range(10, len(d), 6)]
    body, sent = values[:-2], values[-2:]
    u, v = 90, 195
    for t in d[:-12]:
        u = u + (29, 101, 197)[t] & 255
        v = (v << 3 | v >> 5) & 255 ^ u
        u, v = v, u
    if max(values) > 255 or sent != [u, v] or kind <= 3 and n not in ((0,), (3,), (4,), range(1, 9))[kind]:
        return damaged
    if to not in (0, station):
        return None
    head = {"to": to, "serial": serial}
    if kind > 3:
        return {"result": "unknown", **head, "kind": kind}
    if kind == 0:
        return {"result": "alive", **head}
    if kind == 1:
        load = body[0] | body[1] << 8
        return {"result": "load", **head, "load": load - 65536 if load & 0x8000 else load, "sway": body[2]}
    if kind == 2:
        return {"result": "limit", **head, "low": body[0] | body[1] << 8, "high": body[2] | body[3] << 8}
    return {"result": "note", **head, "text": "".join(map(chr, body))}


def transact(kit, txn):
    h = kit.host
    h.ctrl(halt=1)
    h.ctrl(restart=1)
    h.write_reg(0x0C, 0xFF)
    h.tx_push(0, [1])
    h.start(1)
    while not h.status() >> 16 & 1:
        kit.run(300)
    log = list(h.rx_pop(0, h.read_reg(0x188)))
    count = log.pop()
    pairs = [log[i // 16] >> 2 * (i % 16) & 3 for i in range(count - count % 16)]
    if count % 16:
        rest = log[count // 16] >> 32 - 2 * (count % 16)
        pairs += [rest >> 2 * i & 3 for i in range(count % 16)]
    return decode(pairs, txn["station"])
