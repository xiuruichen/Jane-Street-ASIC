PINS = {"L0": 8, "L1": 9, "L2": 10, "ASK": 11, "GOT": 13, "RDY": 14}


def setup(kit):
    kit.load(0, kit.assemble("steps.pasm"), rx_ring=(0, 64))


def seal(data):
    r = 0x4C21
    for b in data:
        for i in range(8):
            t = r >> 15 ^ b >> i & 1
            r = r << 1 & 0xFFFF ^ (0x9A6B if t else 0)
    return r


def signed(v):
    return v - 65536 if v & 0x8000 else v


def transact(kit, txn):
    h = kit.host
    h.halt(1)
    h.restart(1)
    h.start(1)
    old, groups = 0, []
    while not groups or groups[-1][0] != 5:
        for w in kit.drain_rx(0, 1):
            v = 0
            for i in (9, 6, 3, 0):
                p = w >> i & 7
                v = v * 7 + (p - old - 1 & 7)
                old = p
            groups.append((v >> 8, v & 255))
    head = groups[0][1]
    bay, kind = head >> 4, head & 15
    if bay not in (0, txn["bay"]):
        return None
    body = [b for m, b in groups if m == 3]
    out = {"kind": ("SAMPLES", "NOTE", "STAMP")[kind], "bay": bay, "serial": groups[1][1],
           "seal": groups[-2][1] << 8 | groups[-1][1], "calc": seal([head, groups[1][1], *body])}
    if kind == 0:
        out["channel"] = body[0]
        out["values"] = [signed(body[i] << 8 | body[i + 1]) for i in range(1, len(body), 2)]
    elif kind == 1:
        out["text"] = "".join(map(chr, body))
    else:
        out["seconds"] = int.from_bytes(bytes(body[:4]), "big")
        out["parts"] = body[4]
    return out
