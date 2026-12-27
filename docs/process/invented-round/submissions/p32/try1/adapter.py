PINS = {"L0": 0, "L1": 1, "L2": 2, "ASK": 3, "RDY": 13, "SLIP": 14, "GOT": 15}
last = [None]


def setup(kit):
    kit.load(0, kit.assemble("stile.pasm"), rx_ring=(0, 256))
    kit.host.start(1)
    kit.run(100)
    last[0] = None


def transact(kit, txn):
    h = kit.host
    h.write_reg(0x0C, 3)
    h.tx_push(0, [txn["patience"] // 4 + 8])
    while not (st := h.status() >> 16) & 1:
        kit.run(500)
    n = h.read_reg(0x100 + 0x88)
    raw = h.rx_pop(0, n)
    if st & 2:
        return {"status": "broken", "steps": n}
    v = [x & 7 if i % 2 == 0 else 7 - (x & 7) for i, x in enumerate(raw)]
    b = [v[i] | v[i + 1] << 3 | (v[i + 2] & 3) << 6 for i in range(0, n - 2, 3)]
    body, m = b[:-2], len(b) - 2
    s = sum(x * (7 * i + 4) for i, x in enumerate(body, 1)) + 211 * m
    if b[-2] | b[-1] << 8 != 64006 - s % 64007:
        return {"status": "damaged", "bytes": len(b)}
    kind, serial, source, load = b[0] >> 5, b[0] & 31, b[1], body[2:]
    two = [load[i] | load[i + 1] << 8 for i in range(0, len(load) - 1, 2)]
    if kind == 0:
        value = None
    elif kind == 1:
        value = [x - 65536 if x > 32767 else x for x in two]
    elif kind == 2:
        value = "".join(map(chr, load))
    elif kind == 3:
        value = [two[0], load[2]]
    else:
        value = load
    me = (source, serial)
    status = "repeat" if me == last[0] else "ok"
    last[0] = me
    return {"status": status, "kind": kind, "serial": serial, "source": source, "value": value}
