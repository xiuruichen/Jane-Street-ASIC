CODE = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789", (
    ".- -... -.-. -.. . ..-. --. .... .. .--- -.- .-.. -- -. --- .--. --.- .-. ... - ..- ...- .-- -..- -.-- --.. "
    "----- .---- ..--- ...-- ....- ..... -.... --... ---.. ----.").split()))


def setup(kit):
    kit.load(0, kit.assemble("morse.pasm"), tx_ring=(0, 256), rx_ring=(256, 128))
    kit.host.start(1)
    kit.run(1000)


def transact(kit, txn):
    letter = lambda c: "0".join("1" if e == "." else "111" for e in CODE[c])
    keys = "0000000".join("000".join(letter(c) for c in w.upper()) for w in txn["words"])
    keys = "0000" + keys        # the word gap before a transaction: 3 units after the last one, 4 units here
    parts = [keys[i:i + 27] for i in range(0, len(keys), 27)] + ["000"]
    words = [len(p) - 1 | int(p[::-1], 2) << 5 for p in parts]
    kit.host.tx_push(0, words)
    kit.drain_rx(0, len(words), limit=10_000_000)      # the last word has started: the key is up for 3 units
    return None
