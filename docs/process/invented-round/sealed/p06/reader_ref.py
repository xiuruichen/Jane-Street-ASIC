"""RINGSTEP device (hoist unit), built from sheet.md alone. Section numbers refer to that sheet."""

RING = {(0, 0): 0, (0, 1): 1, (1, 1): 2, (1, 0): 3}     # (P1, P0) -> position, section 3

SEEN = 3        # the device sees a wire this many ticks late
SHOWN = 1       # a level that the device drives is on the wire one tick later

# Silence has no maximum on the sheet. 2000 lies beyond the latest Restore (1500), so the device may take a
# message as cut before or after the peer has put its wires back.
SILENCE = (800, 1000, 2000)


def setup(d):
    d.drive("READY", 0)


def ready_off(d, seen):
    """READY falls 0..200 ticks after the real first edge, which was SEEN ticks before ``seen``."""
    yield from d.until(seen - SEEN + d.span(0, 20, 200) - SHOWN)
    d.drive("READY", 0)


def receive(d):
    """Takes one message. Returns (complete, all closed words including the kind word)."""
    words, value, weight = [], 0, 1                     # weight 1: the current word has no digit yet
    last = 0                                            # every message starts from position 0
    silence = d.span(*SILENCE)

    # Only rising edges count. A late Restore of the message before (PACE falls, P0/P1 change) is ignored here.
    seen = yield from d.edge("PACE", "rise")
    d.spawn(ready_off(d, seen))
    while True:
        position = RING[d.level("P1"), d.level("P0")]
        step = (position - last) % 4
        last = position
        if step:
            value += (step - 1) * weight                # least significant digit first
            weight *= 3
        elif weight > 1:
            words.append(value)
            value, weight = 0, 1
        else:                                           # a word without digits ends the message
            yield from d.wait("PACE", 0)                # the exchange is over at this falling edge
            return True, words
        if (yield from d.edge("PACE", "rise", silence)) is None:
            return False, words                         # cut; an unclosed word is dropped


def transact(d, txn, k):
    hoist = txn["hoist"]
    d.drive("READY", 1)
    complete, words = yield from receive(d)
    kind = words[0] if words else None
    rest = words[1:]

    if not complete or kind is None:                    # complete without a kind word: the peer never sends it
        return {"status": "cut", "kind": kind, "words": rest}
    if kind >= 4:
        return {"status": "unknown", "kind": kind, "words": rest}
    if kind <= 2 and rest[0] not in (0, hoist):
        return {"status": "other", "kind": kind, "words": []}
    return {"status": "cue", "kind": kind, "words": rest}
