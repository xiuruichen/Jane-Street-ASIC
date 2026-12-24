def clock(kit, pairs):
    """Clock (TMS, TDI) pairs. Returns TDO of each clock as an int, first clock in bit 0."""
    v = sum((tms | tdi << 1) << 2 * i for i, (tms, tdi) in enumerate(pairs))
    n = len(pairs)
    kit.host.tx_push(0, [n - 1] + [v >> 32 * i & 0xFFFFFFFF for i in range((n + 15) // 16)])
    got = kit.drain_rx(0, n // 32 + 1)
    if n % 32:
        got[-1] >>= 32 - n % 32
    return sum(w << 32 * i for i, w in enumerate(got))


def scan(kit, ir, ir_len, dr, dr_len):
    """IR scan and DR scan from Run-Test/Idle back to Run-Test/Idle. Returns the DR bits from TDO."""
    pairs = [(1, 0), (1, 0), (0, 0), (0, 0)]
    pairs += [(int(i == ir_len - 1), ir >> i & 1) for i in range(ir_len)]
    pairs += [(1, 0), (0, 0)]                       # Update-IR, Run-Test/Idle
    pairs += [(1, 0), (0, 0), (0, 0)]               # Select-DR, Capture-DR, Shift-DR
    start = len(pairs)
    pairs += [(int(i == dr_len - 1), dr >> i & 1) for i in range(dr_len)]
    pairs += [(1, 0), (0, 0)]
    return clock(kit, pairs) >> start & (1 << dr_len) - 1


def setup(kit):
    kit.load(0, kit.assemble("jtag.pasm"), tx_ring=(0, 64), rx_ring=(64, 64))
    kit.host.start(1)
    clock(kit, [(1, 0)] * 8 + [(0, 0)] * 2)
    kit.run(50)


IDCODE, DPACC, APACC = 0b1110, 0b1010, 0b1011
WAIT = 0b001


def access(kit, ir, rnw, a, value=0):
    """One access, sent again as long as the answer is WAIT. Returns the data bits of the answer."""
    for _ in range(100):
        got = scan(kit, ir | 0b11111 << 4, 9, rnw | a << 1 | value << 3, 36)
        if got & 7 != WAIT:
            break
    return got >> 3 & 0xFFFFFFFF


def transact(kit, txn):
    op = txn["op"]
    if op == "idcode":
        return scan(kit, IDCODE | 0b11111 << 4, 9, 0, 33) & 0xFFFFFFFF
    ir = DPACC if op.startswith("dp") else APACC
    if op.endswith("write"):
        access(kit, ir, 0, txn["a"], txn["value"])
        return None
    access(kit, ir, 1, txn["a"])
    return access(kit, DPACC, 1, 3)             # RDBUFF
