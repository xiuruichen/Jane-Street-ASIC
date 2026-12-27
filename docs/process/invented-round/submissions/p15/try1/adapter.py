PINS = {"ASK0": 8, "ASK1": 9, "ASK2": 10, "SAY0": 5, "SAY1": 6, "SAY2": 7, "RDY": 4}
notebook = [0] * 16


def setup(kit):
    notebook[:] = [0] * 16
    kit.load(0, kit.assemble("head.pasm"), tx_ring=(0, 16), rx_ring=(32, 256))
    kit.load(1, kit.assemble("check.pasm"))
    kit.host.exec(0, kit.assemble("oe.pasm").words[0])


def judge(kind, d, txn):
    n = len(d)
    if not (kind in (1, 5) and n == 0 or kind == 2 and n == 3 or kind == 3 and 2 <= n <= 9 or kind == 4 and n == 2):
        return 1
    if kind == 2 and not txn["low"] <= d[0] + 256 * d[1] <= txn["high"]:
        return 2
    if kind == 3 and d[0] + n - 1 > 16 or kind == 4 and (not 1 <= d[1] <= 8 or d[0] + d[1] > 16):
        return 3
    return 0


def transact(kit, txn):
    h = kit.host
    h.ctrl(halt=3)
    h.ctrl(restart=3)
    h.write_reg(0x0C, 0xFF)
    words = [0xF000 | txn["head"] << 8, txn["low"], txn["high"] - txn["low"] + 1]
    words += [sum(notebook[i + j] << 8 * j for j in range(4)) for i in range(0, 16, 4)]
    h.tx_push(0, words + [txn["position"] | (txn["temperature"] & 255) << 16 | txn["flags"] << 24])
    h.start(3)
    log, over = [], False
    while True:
        n = h.read_reg(0x188)
        if n:
            log = (log + list(h.rx_pop(0, n)))[-16:]
        elif over:
            break
        else:
            kit.run(200)
            over = h.status() >> 18 & 1
    head, count = log[-2], log[-1]
    digits = 16 + 4 * (head >> 12 & 15)
    part = digits % 16
    v = sum(w << 32 * i for i, w in enumerate(log[-3 - digits // 16:-3]))
    if part:
        v |= log[-3] >> 32 - 2 * part << 32 * (digits // 16)
    data = [v >> 16 + 8 * i & 255 for i in range(head >> 12 & 15)]
    kind = head >> 4 & 15
    refused = judge(kind, data, txn)
    if kind == 3 and not refused:
        notebook[data[0]:data[0] + len(data) - 1] = data[1:]
    return {"kind": kind, "tag": head >> 8 & 15, "to_all": int(head & 15 == 15), "data": data, "refused": refused,
            "damaged": count >> 12 & 1023, "foreign": count >> 22}
