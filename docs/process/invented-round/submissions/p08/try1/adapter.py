from dataclasses import replace
from lyrebird.crc import CrcConfig

PINS = dict(LINE=0, GATE=13)
state = dict(turn=13)


def setup(kit):
    state["turn"] = 13
    kit.load(0, kit.assemble("wire.pasm"), tx_ring=(0, 64), rx_dest=1)
    brain = kit.assemble("brain.pasm")
    crc = CrcConfig(width=8, poly=0xB3, init=0, refin=True, refout=True, xorout=0, residue=0)
    kit.load(1, replace(brain, config=replace(brain.config, crc_a=crc)), tx_ring=(64, 64), rx_dest=0)
    kit.host.start(1)
    kit.run(100)


def transact(kit, txn):
    h = kit.host
    h.ctrl(halt=3)
    h.ctrl(restart=3)
    h.write_reg(0x0C, 0xFF)
    ask = txn["slot"] << 2 | txn["ceiling"] << 6 | state["turn"] << 14
    r = 0x5C
    for i in range(18):
        x = (r ^ ask >> i) & 1
        r = r >> 1 ^ (0xCD if x else 0)
    h.write_reg(0x230, int(format(r, "08b")[::-1], 2))
    h.tx_push(1, [txn["ceiling"]])
    h.tx_push(0, [ask | r << 18 | 1 << 26])
    h.start(3)
    while not (h.status() >> 16) & 1:
        kit.run(300)
    raw, verdict = h.read_dmem(1, 2)
    if not verdict:
        heat = raw >> 16 & 255
        return dict(outcome="content", heat=heat - (heat >> 7 << 8))
    state["turn"] = state["turn"] + 1 & 15
    return dict(outcome=["full", "trimmed", "deferred"][verdict >> 2 & 3], most=raw >> 12 & 255, least=raw >> 20 & 255,
                soft=raw >> 28, amount=verdict >> 4 & 255)
