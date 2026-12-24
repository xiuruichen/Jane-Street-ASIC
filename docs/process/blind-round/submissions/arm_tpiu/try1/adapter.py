TXNS = 3
frame, aux, count = [], 0, 0


def put(value, is_id=False):
    """Add one source byte or ID change to the frame. Returns the wire bytes: the frame's slot, and the aux byte after slot 14."""
    global aux
    slot = len(frame)
    if slot % 2:
        out = [value]
    elif is_id:
        out = [value << 1 | 1]
    else:
        out = [value & 0xFE]
        aux |= (value & 1) << slot // 2
    frame.append(out[0])
    if len(frame) == 15:
        out.append(aux)
        frame.clear()
        aux = 0
    return out


def setup(kit):
    global aux, count
    frame.clear()
    aux = count = 0
    kit.load(0, kit.assemble("uart.pasm"), tx_ring=(0, 256))
    kit.host.start(1)
    kit.run(200)


def transact(kit, txn):
    global count
    out = [0xFF, 0xFF, 0xFF, 0x7F] + put(1, True) if count == 0 else []
    for b in txn["data"]:
        out += put(b)
    count += 1
    if count == TXNS:                   # flush: NULL source, zeros to the end of the frame
        if len(frame) % 2:
            out += put(0)
        out += put(0, True)
        while frame:
            out += put(0)
    kit.host.tx_push(0, out)
    return None
