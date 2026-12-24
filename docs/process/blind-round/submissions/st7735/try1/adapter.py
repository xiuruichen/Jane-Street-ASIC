SLEEP_OUT = 7_200_000 + 600     # 120 ms
ready = 0


def setup(kit):
    global ready
    ready = 0
    kit.load(0, kit.assemble("st7735.pasm"), tx_ring=(0, 256), rx_ring=(256, 16))
    kit.host.start(1)
    kit.run(200)


def transact(kit, txn):
    global ready
    if kit.cycle < ready:
        kit.run(ready - kit.cycle)
    frame = [(0, txn["cmd"])] + [(1, d) for d in txn["data"]]
    words = []
    for dcx, byte in frame:
        w = 0
        for i in range(7, -1, -1):
            w = w << 2 | dcx << 1 | byte >> i & 1
        words.append(w << 16)
    words[-1] |= 1 << 15
    for i in range(0, len(words), 64):          # the engine empties the ring faster than SPI fills it
        kit.host.tx_push(0, words[i:i + 64])
    kit.drain_rx(0, 1)                          # CSX is high again
    if txn["cmd"] == 0x11:
        ready = kit.cycle + SLEEP_OUT
    return None
