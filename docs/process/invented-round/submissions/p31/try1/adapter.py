from math import ceil, floor

PINS = {"LINE": 8, "READY": 13}
LOG = 0                     # queue of E1 in DMEM, filled by E0 with the samples; a restart empties it
FIRST = 227                 # clocks from the rising edge of the start mark to the middle of the first sample's uncertainty
STEP = 6
FUZZ = 9                    # largest distance of a sampled edge from its ideal place


def setup(kit):
    kit.load(0, kit.assemble("sampler.pasm"), rx_dest=1)
    kit.load(1, kit.assemble("guard.pasm"), tx_ring=(LOG, 256))


def edges(words):
    """Clocks from the rising edge of the start mark to every later edge."""
    out, level, t = [], 1, FIRST
    for w in words:
        for i in range(32):
            if w >> i & 1 != level:
                level ^= 1
                out.append(t - STEP / 2)
            t += STEP
    return out


def slots(times):
    """Levels of the slots from the rising edge of the start mark to the last falling edge."""
    lo, hi, out, last, level = 57.0, 63.0, [], 0, 1
    for t in times:
        s = (lo + hi) / 2
        i = max(last + 1, floor(t / s + 0.5))
        lo, hi = max(lo, (t - FUZZ) / i), min(hi, (t + FUZZ) / i)
        if lo > hi:
            lo = hi = (lo + hi) / 2
        out += [level] * (i - last)
        last, level = i, level ^ 1
    return out


def rotl(v, r):
    return (v << r | v >> 8 - r) & 255


def signed(lo, hi):
    v = lo | hi << 8
    return v - 65536 if v & 0x8000 else v


def decide(s, unit, site):
    def result(status, *rest):
        return dict(zip(("status", "unit", "kind", "serial", "values"), (status, *rest, None, None, None, None)))

    s = s[7:] + [0] * 400
    before, data, pos, need = 0, [], 0, 5
    while len(data) < need:
        v = 0
        for _ in range(2):
            e, d3, d2, m, d1, d0 = s[pos:pos + 6]
            pos += 6
            if e == before or m == d2:
                return result("broken")
            before = d0
            v = v << 4 | d3 << 3 | d2 << 2 | d1 << 1 | d0
        data.append(v)
        if len(data) == 3:
            if v > 16:
                return result("length")
            need = 5 + v
    if s[pos] == before:
        return result("broken")
    p, q = site >> 8, site & 255
    for b in data[:-2]:
        p = rotl(p ^ b, 3) + q & 255
        q = rotl(q ^ p, 1)
    if data[-2:] != [p, q]:
        return result("check")
    to, kind, serial, n, pay = data[0] >> 4, data[0] & 15, data[1], data[2], data[3:-2]
    if to not in (unit, 15):
        return result("other", to)
    if kind == 1 and n == 4:
        values = [pay[0] | pay[1] << 8, signed(pay[2], pay[3])]
    elif kind == 2 and n and not n & 1:
        values = [signed(pay[i], pay[i + 1]) for i in range(0, n, 2)]
    elif kind == 3 and n == 3:
        values = [pay[0], pay[1] | pay[2] << 8]
    elif kind == 4 and n == 0:
        values = []
    else:
        return result("unknown", to, kind, serial, pay)
    return result("good", to, kind, serial, values)


def transact(kit, txn):
    h = kit.host
    h.ctrl(halt=3)
    h.ctrl(restart=3)
    h.write_reg(0x0C, 0xFF)
    h.start(3)
    while not h.status() >> 16 & 1:
        kit.run(300)
    h.halt(3)
    n = h.read_reg(0x200 + 0x60)
    n = n[0] if isinstance(n, list) else n
    return decide(slots(edges(h.read_dmem(LOG, n - LOG))), txn["unit"], txn["site"])
