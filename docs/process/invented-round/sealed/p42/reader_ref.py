"""CAIRN probe (the device), built from sheet.md alone. Interface: see softbench.py."""

KIND_CODE = {"alive": 0, "reading": 1, "alarm": 2, "note": 3}
RING = ((0, 0), (1, 0), (1, 1), (0, 1))     # position -> (LA, LB)
LANES = ("LA", "LB")
REST = 400                                  # WAKE fall to the next WAKE rise, minimum
LANE_SETUP = 20                             # last lane change to the next STEP rise, minimum


def setup(d):
    for name in ("WAKE", "STEP", "LA", "LB"):
        d.drive(name, 0)
    d.mem["serial"] = 0
    d.mem["wake_fell"] = None
    d.mem["pos"] = 0


# ---- contents of a frame ----
def low_first(value, count):
    return [(value >> (8 * i)) & 0xFF for i in range(count)]


def body_of(txn):
    kind = txn["kind"]
    if kind == "alive":
        return low_first(txn["uptime"], 3) + low_first(txn["supply"], 2)
    if kind == "reading":
        return [16 * txn["channel"] + txn["places"]] + low_first(txn["value"] & 0xFFFFFF, 3)
    if kind == "alarm":
        return [txn["code"]] + low_first(txn["age"], 2)
    return [ord(ch) for ch in txn["text"]]


def rotl(value, by):
    return ((value << by) | (value >> (8 - by))) & 0xFF


def check_of(cells):
    p, q = 0x5A, 0xC3
    for c in cells:
        p = rotl(p ^ c, 3)
        q = rotl((q + p) & 0xFF, 1)
    return p, q


# ---- wires ----
def pulse(d, high):
    d.drive("STEP", 1)
    yield from d.sleep(high)
    d.drive("STEP", 0)


def low_time(d, low, pos):
    """The low time that starts now (STEP has just fallen); the lanes move to ``pos`` in it, each on its own."""
    start = d.t
    old, new = RING[d.mem["pos"]], RING[pos]
    moves = []
    for i, lane in enumerate(LANES):
        if old[i] != new[i]:
            moves.append((d.span(0, low // 2, low - LANE_SETUP), lane, new[i]))
    for offset, lane, level in sorted(moves):
        yield from d.until(start + offset)
        d.drive(lane, level)
    d.mem["pos"] = pos
    yield from d.until(start + low)


def pause(d):
    return d.span(100, 120, 160)


def send_frame(d, cells, heralds):
    if d.mem["wake_fell"] is not None:
        yield from d.until(d.mem["wake_fell"] + REST)
    d.mem["pos"] = 0
    d.drive("WAKE", 1)
    yield from d.sleep(d.span(600, 900, 1500))                  # lead
    for h in range(heralds):
        if h:
            yield from low_time(d, pause(d), 0)
        yield from pulse(d, d.span(200, 240, 300))
    for index, cell in enumerate(cells):
        sign = -1 if index % 2 else 1
        for i, shift in enumerate((6, 4, 2, 0)):
            pos = (d.mem["pos"] + sign * ((cell >> shift) & 3)) % 4
            low = d.span(40, 50, 70) if i else pause(d)
            yield from low_time(d, low, pos)
            yield from pulse(d, d.span(40, 50, 70))
    yield from low_time(d, pause(d), 0)                         # back to position 0, no data
    yield from pulse(d, d.span(200, 240, 300))                  # closing step
    yield from d.sleep(d.span(100, 150, 300))                   # tail
    d.drive("WAKE", 0)
    d.mem["wake_fell"] = d.t
    yield from d.wait("WAKE", 0)                                # return only after the wire has fallen


def transact(d, txn, k):
    body = body_of(txn)
    if not body:                                                # empty note: no frame, serial stays
        return None
    serial, n = d.mem["serial"], len(body)
    head = KIND_CODE[txn["kind"]] << 6 | txn["station"] << 3 | serial
    size = (n - 1) << 4 | (15 - (n - 1))
    cells = [head, size] + body
    p, q = check_of(cells)
    cells += [p, q]
    yield from send_frame(d, cells, 2 if txn["kind"] == "alarm" else 1)
    d.mem["serial"] = (serial + 1) % 8
    return {"serial": serial, "cells": len(cells), "check": 256 * p + q}
