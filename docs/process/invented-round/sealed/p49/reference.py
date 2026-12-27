"""A correct SEPTAL device, with planted faults. See sheet.md."""

FAULTS = {
    "check_start": "wrong 'calc'",              # seal calculated from start value 0xFFFF
    "check_bit_order": "wrong 'calc'",          # bits taken most significant first
    "rest_in_check": "wrong 'calc'",            # REST bytes run through the seal calculation
    "byte_order": "wrong 'values'",             # samples read low byte first
    "unsigned": "wrong 'values'",               # samples not taken as signed
    "got_late": "GOT did not follow ASK",       # one acknowledgement after the peer gave up
    "gives_up": "returned before the parcel was over",      # parcel abandoned after 3000 ticks without a request
    "ready_late":"RDY fell",                   # RDY falls after more than 400 ticks
    "ready_early": "RDY rose before",           # RDY rises before transact is called
    "extra_got": "without a request",           # the return to posture 0 is acknowledged like a step
    "skips_last": "not taken",                  # the last exchange is left out
    "other_bay": "for another bay",             # a parcel for another bay is handed over
    "judges_seal": "a dict is due",             # None returned if the seal does not agree
}

HEAD, SERIAL, BODY, SEAL_A, SEAL_B, REST = 1, 2, 3, 4, 5, 7
LAST = 9


def setup(d):
    d.drive("GOT", 0)
    d.drive("RDY", 0)


def feed(r, byte, fault):
    for i in range(8):
        b = (byte >> (7 - i if fault == "check_bit_order" else i)) & 1
        t = (r >> 15) ^ b
        r = (r << 1) & 0xFFFF
        if t:
            r ^= 0x9A6B
    return r


def transact(d, txn, k):
    fault = d.fault
    if fault == "skips_last" and k == LAST:
        yield from d.sleep(100)
        return None
    yield from d.sleep(d.span(20, 200, 800))
    d.drive("RDY", 1)

    r = 0xFFFF if fault == "check_start" else 0x4C21
    old, first = 0, True
    head = serial = seal = 0
    body = []
    while True:
        value = 0
        for level in (1, 0, 1, 0):
            t = yield from d.wait("ASK", level, 3000 if fault == "gives_up" else None)
            if t is None:
                d.drive("RDY", 0)
                return None
            if first:
                first = False
                yield from d.sleep(500 if fault == "ready_late" else d.span(4, 60, 380))
                d.drive("RDY", 0)
                if fault == "got_late" and k == 2:
                    yield from d.sleep(101_000)
            yield from d.sleep(d.span(2, 20, 120))
            posture = d.level("L0") + 2 * d.level("L1") + 4 * d.level("L2")
            d.drive("GOT", level)
            value = 7 * value + (posture - old - 1) % 8
            old = posture
        mark, byte = divmod(value, 256)
        if mark == HEAD:
            head = byte
        elif mark == SERIAL:
            serial = byte
        elif mark == BODY:
            body.append(byte)
        elif mark == SEAL_A:
            seal = 256 * byte
        elif mark == SEAL_B:
            seal += byte
            break
        if mark in (HEAD, SERIAL, BODY) or (mark == REST and fault == "rest_in_check"):
            r = feed(r, byte, fault)

    yield from d.sleep(d.span(10, 100, 300))
    if fault == "extra_got":
        yield from d.sleep(250)
        d.drive("GOT", 1)
        yield from d.sleep(60)
        d.drive("GOT", 0)
        yield from d.sleep(60)
    if fault == "ready_early":
        d.drive("RDY", 1)

    bay, kind = divmod(head, 16)
    if bay not in (0, txn["bay"]) and fault != "other_bay":
        return None
    if fault == "judges_seal" and seal != r:
        return None
    out = {"kind": ("SAMPLES", "NOTE", "STAMP")[kind], "bay": bay, "serial": serial}
    if kind == 0:
        order = "little" if fault == "byte_order" else "big"
        out["channel"] = body[0]
        out["values"] = [int.from_bytes(bytes(body[i:i + 2]), order, signed=fault != "unsigned")
                         for i in range(1, len(body), 2)]
    elif kind == 1:
        out["text"] = "".join(chr(b) for b in body)
    else:
        out["seconds"] = int.from_bytes(bytes(body[:4]), "big")
        out["parts"] = body[4]
    out["seal"], out["calc"] = seal, r
    return out
