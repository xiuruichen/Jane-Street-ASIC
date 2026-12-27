PINS = dict(LEFT=0, RIGHT=1, WAKE=2)
state = dict(tally=0)


def octal(v, n):
    return [v >> 3 * i & 7 for i in range(n - 1, -1, -1)]


def frame(kind, copy, tally, station, body):
    head = [kind, copy, tally] + octal(station, 2)
    s = sum((f + 1) * (7 + 11 * i) for i, f in enumerate(head + body))
    check = 4092 - s % 4093
    steps = []
    for f in head + [8] + body + [8] + octal(check, 4):
        steps += divmod(f, 3)
    return check, steps


def setup(kit):
    state["tally"] = 0
    kit.load(0, kit.assemble("send.pasm"), tx_ring=(0, 64))
    kit.host.start(1)
    kit.run(100)


def transact(kit, txn):
    h = kit.host
    kind, tally = txn["kind"], state["tally"]
    state["tally"] = tally + 1 & 7
    body = [] if kind == 5 else [txn["line"]]
    if kind == 1:
        body += octal(txn["tension"], 5) + octal(txn["trend"] + 256, 3)
    elif kind == 2:
        body += [txn["cause"]] + octal(txn["peak"], 5)
    elif kind == 3:
        body.append(len(txn["text"]) - 1)
        for c in txn["text"]:
            body += octal(ord(c) - 32, 2)
    elif kind == 4:
        body.append(len(txn["readings"]) - 1)
        for v in txn["readings"]:
            body += octal(v, 4)
    copies = 2 if kind == 2 else 1
    stream, at, checks = copies - 1 << 12, 15, []
    for copy in range(copies):
        check, steps = frame(kind, copy, tally, txn["station"], body)
        checks.append(check)
        levels, lanes = [5, 7], 3
        for s in steps:
            lanes ^= s + 1
            levels.append(4 | lanes)
        if not copy:
            stream |= len(steps) - 1 << 3
        for v in levels:
            stream |= v << at
            at += 3
    h.ctrl(halt=1)
    h.ctrl(restart=1)
    h.write_reg(0x0C, 0xFF)
    h.tx_push(0, [stream >> i & 0x3FFFFFFF for i in range(0, at, 30)])
    h.start(1)
    while not (h.status() >> 16) & 1:
        kit.run(300)
    return dict(tally=tally, checks=checks)
