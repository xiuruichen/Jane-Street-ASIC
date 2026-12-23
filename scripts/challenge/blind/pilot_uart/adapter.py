def setup(kit):
    kit.load(0, kit.assemble("uart_tx_line.pasm", PIN=13), tx_ring=(0, 16))
    kit.host.start(1)


def transact(kit, txn):
    kit.host.tx_push(0, txn["data"])
    kit.run(60_000)
