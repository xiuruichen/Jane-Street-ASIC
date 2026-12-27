from dataclasses import replace

from lyrebird.crc import CrcConfig

PINS = {"CK": 13, "DQ": 1}
E1TX, E0TX = 0, 64          # DMEM: E1's queue is also the log of the peer's frames
STATES = {0: "done", 3: "unsure", 4: "declined", 5: "refused", 6: "silent", 7: "garbled"}


def crc(data, r=0x51E7):
    for b in data:
        for i in (7, 0, 6, 1, 5, 2, 4, 3):
            x = r >> 15 ^ b >> i & 1
            r = r << 1 & 0xFFFF
            if x:
                r ^= 0x0163
    return r


def words(parts):
    """bytes of a frame in groups, to queue words (the last byte of the last group ends the frame)"""
    out = []
    for j, p in enumerate(parts):
        w = 0
        for i, b in enumerate(p):
            w |= (b | (256 if j == len(parts) - 1 and i == len(p) - 1 else 0)) << 9 * i
        out.append(w | 1 << 9 * len(p))
    return out


def block(data, cut, limits):
    c = crc(data)
    data = [*data, c & 255, c >> 8]
    a, b = cut
    return words([data[:a], data[a:b], data[b:]]) + [limits]


def setup(kit):
    kit.load(0, kit.assemble("wire.pasm"), tx_ring=(E0TX, 64), rx_dest=1)
    prog = kit.assemble("brain.pasm")
    cfg = replace(prog.config,
                  crc_a=CrcConfig(16, 0x0163, 0x51E7, False, False, 0, 0),
                  crc_b=CrcConfig(16, 0x0163, 0xAE18, False, False, 0, 0))
    kit.load(1, replace(prog, config=cfg), tx_ring=(E1TX, 64), rx_dest=0)


def transact(kit, txn):
    h = kit.host
    tag, amount = txn["tag"], txn["amount"]
    lim = txn["least"] << 16 | txn["most"]
    ask = [tag, txn["well"], amount & 255, amount >> 8]
    q = block([0x35, *ask], (3, 6), lim) + block([0x36, *ask], (3, 6), lim) + block([0x17, tag], (2, 3), lim)
    for cause in (1, 2, 3):
        q += block([0x69, tag, cause], (2, 4), 0)
    q += [0x5A | tag << 9 | 1 << 18]
    h.ctrl(halt=3)
    h.ctrl(restart=3)
    h.write_reg(0x0C, 0xFF)
    h.write_reg(0x200 + 0x30, crc([0x5A, tag]))
    h.tx_push(1, [tag << 2 | 2 << 10])
    h.tx_push(0, q)
    h.start(3)
    while not (st := h.status() >> 16 & 0xF9):
        kit.run(500)
    state = next(s for i, s in STATES.items() if st >> i & 1)
    log = h.read_dmem(E1TX, h.read_reg(0x200 + 0x60))
    frames, i = [], 2               # start value, limits
    while i < len(log):
        f = []
        while True:
            w = log[i]
            i += 1
            if w == 0xFFFFFFFF:
                break
            f.append(w >> 16 & 255)
            if w >> 14 & 3:
                break
        frames.append(f)
        i += 1                      # the next limits word
    r = dict(state=state, second=0, amount=None, wait=None, given=None, left=None, reason=None)
    two = lambda f, i: f[i] | f[i + 1] << 8
    asks = len(frames) - (state in ("done", "unsure"))
    r["second"] = int(asks == 2)
    if state in ("done", "unsure", "declined"):
        offer = frames[asks - 1]
        r["amount"], r["wait"] = two(offer, 2), two(offer, 4)
    if state == "done":
        r["given"], r["left"] = two(frames[-1], 2), two(frames[-1], 4)
    if state == "refused":
        r["reason"] = frames[-1][2]
    return r
