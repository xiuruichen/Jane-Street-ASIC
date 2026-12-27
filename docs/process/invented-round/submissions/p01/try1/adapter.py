PINS = {"L0": 0, "L1": 1, "L2": 2, "STEP": 3, "TOOK": 8}
KNOT, TWIN, CLOSE = 5, 6, 7


def setup(kit):
    kit.load(0, kit.assemble("play.pasm"), tx_ring=(0, 128))
    kit.host.start(1)
    kit.run(100)


def number(v):
    out = [(v & 3) + 1]
    while v := v >> 2:
        out.append((v & 3) + 1)
    return out


def message(t):
    """advances of all steps, number of twins"""
    if t["kind"] == "knit":
        out = [5, t["yarn"] + 1, KNOT, *number(t["course"]), KNOT]
        last, twins = None, 0
        for b in t["needles"]:
            if b == last:
                out.append(TWIN)
                twins += 1
            else:
                out += [(b >> s & 3) + 1 for s in (0, 2, 4, 6)]
            last = b
        return out + [CLOSE], twins
    if t["kind"] == "rack":
        o = t["offset"]
        return [6, 2 if o < 0 else 1, KNOT, *number(abs(o)), CLOSE], 0
    r = t["reason"]
    return [7, (r & 3) + 1, (r >> 2) + 1, KNOT, *number(t["wait"]), CLOSE], 0


def transact(kit, txn):
    adv, twins = message(txn)
    p, words = 0, []
    for a in adv:
        p = (p + a) & 7
        words.append(p)
    if len(adv) & 1:
        words.append(0)             # home edge
    words.append(8)
    h = kit.host
    h.write_reg(0x0C, 1)
    h.tx_push(0, words)
    while not h.status() >> 16 & 1:
        kit.run(500)
    return {"steps": len(adv), "twins": twins}
