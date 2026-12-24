FRAME, TAIL, CAP = 21 * 50000, 1100000, 5950000


def setup(kit):
    kit.load(0, kit.assemble("dsi.pasm"), tx_ring=(0, 64), rx_ring=(64, 64))
    kit.host.start(1)
    kit.run(200)


def transact(kit, txn):
    levels = [1]
    for i in range(7, -1, -1):
        b = txn["data"] >> i & 1
        levels += [b, 1 - b]
    levels += [0] * 4
    kit.host.tx_push(0, sum(v << i for i, v in enumerate(levels)))
    kit.drain_rx(0, 1)                          # the frame starts now
    if kit.cycle + FRAME + 15000 + TAIL < CAP:  # otherwise the frame ends inside the tail of the run
        kit.run(FRAME + 15000)
    return None
