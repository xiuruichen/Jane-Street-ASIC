from dataclasses import replace

from lyrebird.crc import CrcConfig

PINS = {"LINE": 0, "BEAT": 13, "RDY": 14}
LOG, E0TX = 0, 32           # DMEM: E1's queue is also the log of the request


def setup(kit):
    kit.load(0, kit.assemble("wire.pasm"), tx_ring=(E0TX, 32), rx_dest=1)
    prog = kit.assemble("brain.pasm")
    cfg = replace(prog.config, crc_a=CrcConfig(8, 0xCB, 0xB6, True, True, 0, 0))
    kit.load(1, replace(prog, config=cfg), tx_ring=(LOG, 32), rx_dest=0)


def transact(kit, txn):
    h = kit.host
    c = txn["card"]
    h.ctrl(halt=3)
    h.ctrl(restart=3)
    h.write_reg(0x0C, 0xFF)
    h.tx_push(0, [txn["badge"] | txn["stock"] << 8 | txn["heat"] << 24, txn["wear"],
                  c[0] | c[1] << 8, c[2] | c[3] << 8, c[4] | c[5] << 8 | 1 << 31])
    h.start(3)
    while True:
        st = h.status() >> 16
        if st & 1 or st & 6 == 6:
            break
        kit.run(300)
    log = [w >> 24 for w in h.read_dmem(LOG, 10)[1::2]]
    kind, tag, n = log[0] & 3, log[0] >> 2 & 7, log[0] >> 5
    body = log[1:1 + n]
    if kind == 0:
        return {"kind": "look", "tag": tag, "from": body[0]}
    if kind == 2:
        return {"kind": "note", "tag": tag, "text": body}
    v = body[0] | body[1] << 8
    if kind == 1:
        return {"kind": "draw", "tag": tag, "amount": v, "granted": int(v <= txn["stock"])}
    return {"kind": "tell", "tag": tag, "time": v}
