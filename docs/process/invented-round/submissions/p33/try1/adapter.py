PINS = dict(DA=0, DB=1, STEP=2, TOOK=14, RDY=15)
BODY = {3: 0, 5: 24, 10: 8, 12: 0}
state = {}


def setup(kit):
    state["held"] = False
    kit.load(0, kit.assemble("steps.pasm"), tx_ring=(0, 64), rx_dest=1)
    kit.load(1, kit.assemble("mind.pasm"), tx_ring=(64, 128), rx_ring=(192, 16))
    kit.host.start(1)
    kit.run(100)


def transact(kit, txn):
    h = kit.host
    h.ctrl(halt=3)
    h.ctrl(restart=3)
    h.write_reg(0x0C, 0xFF)
    held = state["held"]
    level = 6 | txn["stock"] << 4 | (txn["temp"] & 255) << 20 | 1 << 28
    deny = 0xE | (1 if held else 2) << 4 | 1 << 8
    h.tx_push(0, [0, txn["pod"], level, 0xFFFFFFFE if held else txn["top_speed"], deny, txn["stock"], 0, 0xFFFFFFFF])
    h.start(3)
    while not (h.status() >> 16) & 1:
        kit.run(300)
    n = h.read_reg(0x260) & 0xFFFF
    return result(h.read_dmem(64, min(n, 60)), txn, held)


def num(bits):
    return sum(b << i for i, b in enumerate(bits))


def result(log, txn, held):
    bits, k, end = [], 0, None
    while True:
        if len(bits) == end:
            k += 7
            end = None
        c = log[k]
        k += 1
        if c > 1:
            break
        bits.append(c)
        if len(bits) == 8:
            body = BODY.get(num(bits[4:]))
            if body is not None:
                end = 8 + body
            if body == 0:
                k += 7
                end = None
    damaged = dict(event="damaged")
    if c != 3 or len(bits) < 8 or body is None or len(bits) != 20 + body:
        return damaged
    r = 0x9D2
    for b in bits:
        r = r << 1 ^ b << 12
        if r & 0x1000:
            r ^= 0x14B7
    if r:
        return damaged
    pod, verb = num(bits[:4]), num(bits[4:8])
    if pod not in (15, txn["pod"]):
        return dict(event="foreign")
    if verb == 10:
        state["held"] = True
        return dict(event="hold", reason=num(bits[8:16]))
    if verb == 12:
        state["held"] = False
        return dict(event="free")
    if verb == 3:
        return dict(event="gauge")
    volume, speed = num(bits[8:24]), num(bits[24:32])
    cause = 1 if held else 2 if speed > txn["top_speed"] else 3 if volume > txn["stock"] else 0
    if cause:
        return dict(event="deny", cause=cause, volume=volume, speed=speed)
    return dict(event="grant", volume=volume, speed=speed)
