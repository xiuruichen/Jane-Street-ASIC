SEG = {"0": "abcdef", "1": "bc", "2": "abdeg", "3": "abcdg", "4": "bcfg", "5": "acdfg", "6": "acdefg", "7": "abc",
       "8": "abcdefg", "9": "abcdfg", "A": "abcefg", "B": "cdefg", "C": "adef", "D": "bcdeg", "E": "adefg", "F": "aefg"}


def setup(kit):
    kit.load(0, kit.assemble("seg.pasm"), tx_ring=(0, 64), rx_ring=(64, 16))
    kit.host.start(1)
    kit.run(200)


def transact(kit, txn):
    words = [sum(1 << "abcdefg".index(s) for s in SEG[c.upper()]) | (dp & 1) << 7
             for c, dp in zip(txn["digits"], txn["dp"])]
    kit.host.tx_push(0, words + [0x100])
    kit.drain_rx(0, 1)
    return None
