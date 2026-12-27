PINS = {"RIM": 8, "RDY": 13}
NAMES = {1: "BEAT", 2: "STRAIN", 3: "HEAT", 4: "LAST"}
SIZES = {1: (2,), 2: (2, 4, 6, 8, 10, 12), 3: (3,), 4: (0,)}


def setup(kit):
    kit.load(0, kit.assemble("rim.pasm"), tx_ring=(0, 16), rx_ring=(32, 256))
    kit.host.start(1)
    kit.run(200)


def check(data):
    r = 0xC3A5
    for b in data:
        for i in range(8):
            f = r >> 15 ^ b >> i & 1
            r = r << 1 & 0xFFFF
            if f:
                r ^= 0x755B
    return r


def word(body, i, signed):
    v = body[i] | body[i + 1] << 8
    return v - 65536 if signed and v & 0x8000 else v


def decode(letters, rotor):
    """The first letter is the bar of the first message; two bars in a row stand for the silence at the end."""
    restarts, bits, before = -1, [], None

    def result(status, kind=None, seq=None, values=None):
        return {"status": status, "restarts": max(restarts, 0), "bytes": len(bits) // 8,
                "kind": kind, "seq": seq, "values": values}

    for k, x in enumerate(letters):
        if x == 3:
            if letters[k + 1:k + 2] == [3] and letters[k + 2:k + 3] != [3] or before == 3:
                return result("cut")
            restarts, bits, before = restarts + 1, [], 3
            continue
        old = 1 if before == 3 else before
        if x == old:
            return result("slip")
        bits.append(0 if (old + 1) % 3 == x else 1)
        before = x
        if len(bits) < 16:
            continue
        n = sum(b << i for i, b in enumerate(bits[8:12]))
        if len(bits) < 8 * (n + 4):
            continue
        data = [sum(b << i for i, b in enumerate(bits[j:j + 8])) for j in range(0, 8 * (n + 2), 8)]
        if sum(b << 15 - i for i, b in enumerate(bits[-16:])) != check(data):
            return result("check")
        if data[0] & 31 != rotor:
            return result("foreign")
        kind, seq, body = data[0] >> 5, data[1] >> 4, data[2:]
        if n not in SIZES.get(kind, ()):
            return result("strange", None, seq, body)
        if kind == 1:
            values = [word(body, 0, False)]
        elif kind == 2:
            values = [word(body, i, True) for i in range(0, n, 2)]
        elif kind == 3:
            values = [body[0], word(body, 1, True)]
        else:
            values = []
        return result("ok", NAMES[kind], seq, values)


def transact(kit, txn):
    h = kit.host
    h.ctrl(halt=1)
    h.ctrl(restart=1)
    h.write_reg(0x0C, 0xFF)
    h.tx_push(0, [1])
    h.start(1)
    log, over = [], False
    while True:
        n = h.read_reg(0x188)
        if n:
            log += h.rx_pop(0, n)
        elif over:
            break
        else:
            kit.run(300)
            over = h.status() >> 16 & 1
    return decode([w >> i & 3 for w in log for i in range(0, 32, 2)], txn["rotor"])
