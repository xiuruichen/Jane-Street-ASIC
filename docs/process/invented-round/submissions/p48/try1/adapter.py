from dataclasses import replace

from lyrebird.crc import CrcConfig

PINS = {"LINE": 0, "RDY": 13}
LOG, E0TX = 0, 64


def setup(kit):
    kit.load(0, kit.assemble("wire.pasm"), tx_ring=(E0TX, 16), rx_dest=1)
    brain = kit.assemble("brain.pasm")
    good = CrcConfig(width=16, poly=1, init=0, refin=False, refout=False, xorout=0, residue=0)      # always crc_ok
    kit.load(1, replace(brain, config=replace(brain.config, crc_b=good)), tx_ring=(LOG, 64), rx_dest=0)


def flip(v):
    return int(f"{v:08x}"[::-1], 16)


def transact(kit, txn):
    h = kit.host
    own, stock, lot = txn["id"], txn["stock"], txn["lot"]
    free, room = stock - txn["reserve"], txn["cap"] - stock
    h.ctrl(halt=3)
    h.ctrl(restart=3)
    h.write_reg(0x0C, 0xFF)
    h.tx_push(0, [flip(lot << 16 | stock), stock << 16 | free, stock << 16 | room])
    h.tx_push(1, [(-own & 15) << 28 | 90])
    h.start(3)
    while not h.status() >> 18 & 1:
        kit.run(300)
    n = h.read_reg(0x200 + 0x60) - LOG - 1              # nibbles heard, and those of a reply
    sealed = h.status() >> 19 & 1
    words = h.read_dmem(LOG + 1, min(n, 22))
    nib = [w & 15 for w in words]
    total = 6 + 2 * nib[3] if n >= 4 else 99
    if n < total:
        kit.run(1000)                                   # LINE has to be high for 360 ticks
        return {"event": "cut", "groups": n}
    nib, check = nib[:total - 2], nib[total - 2] | nib[total - 1] << 4
    if check != 240 - (90 + sum((5 * i + 3) * v for i, v in enumerate(nib))) % 241:
        return {"event": "damaged"}
    to, kind, turn = nib[:3]
    body = [nib[i] | nib[i + 1] << 4 for i in range(4, len(nib), 2)]
    if to == 15:
        return {"event": "heard", "turn": turn, "data": body}
    if to != own:
        return {"event": "other", "to": to}
    verdict, moved, new = 12, 0, stock
    if kind in (1, 12):
        verdict = 3
    if kind == 6:
        want, floor = body[0] | body[1] << 8, body[2] | body[3] << 8
        verdict, moved = (3, want) if want <= free else (5, free) if floor <= free else (10, 0)
        new = stock - moved
    if kind == 9:
        amount = body[0] | body[1] << 8
        verdict, moved = (3, amount) if amount <= room else (5, room)
        new = stock + moved
    return {"event": "served", "kind": kind, "turn": turn, "verdict": verdict, "moved": moved if sealed else 0,
            "stock": new if sealed else stock, "sealed": sealed, "data": body if kind == 12 else []}
