#!/usr/bin/env python3
"""Makes docs/process/invented-round/grid.json: one row of required properties for each protocol to invent.

    python scripts/challenge/invented/make_grid.py [--check]

Every property list is balanced, then shuffled with a fixed seed. The rows were pushed before any protocol existed.
"""
import json
import random
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parents[3] / "docs/process/invented-round/grid.json"

FLOW = {
    "send": "one way: the device sends, the peer listens",
    "receive": "one way: the peer sends, the device listens and hands over what it received",
    "ask": "two way: the device starts each exchange, the peer answers, and what the device does next depends on the answer",
    "serve": "two way: the peer starts each exchange, the device receives, decides and replies in time",
}
CLOCK = {
    "device-clock": "a separate clock wire driven by the device",
    "peer-clock": "a separate clock wire driven by the peer",
    "async": "no clock wire: agreed bit times, with a start mark",
    "self-clocked": "no clock wire: the timing is recovered from the coding itself (pulse widths, gaps or transitions)",
    "multi-wire": "no separate clock: symbols are changes of state on three or more wires at once",
    "handshake": "no fixed rate: each step is requested on one wire and acknowledged on another",
}
WIRING = {
    "separate": "every wire has one driver",
    "turnaround": "at least one wire is driven by both sides in turn, with a defined handover",
    "open-drain": "at least one shared wire with a pull-up, which both sides only pull low",
}
CHECK = {
    "none": "no check field",
    "parity": "parity bits of your own arrangement",
    "sum": "an arithmetic check of your own (sums, weights, complements)",
    "crc": "a cyclic code with a polynomial, start value and bit order of your own choice",
    "mixed": "a check of your own that is neither a plain sum nor a cyclic code",
}
DEADLINE = {
    "none": "no reply deadline",
    "fast": "the device must react to the message it just received within a deadline that you choose between 1 and 2.5 microseconds",
    "medium": "the device must react to the message it just received within a deadline that you choose between 4 and 10 microseconds",
}
ERRORS = {
    "none": "no error handling",
    "flag": "the device must recognise damaged messages and report them as damaged",
    "silent": "the device must stay silent on a damaged or foreign request and answer the next good one",
    "error-reply": "the device must answer a damaged or impossible request with a defined error reply",
    "resend": "the peer sometimes refuses or damages a message, and the device must repeat it a defined number of times",
    "timeout": "the peer sometimes does not answer, and the device must notice within a time window and carry on",
    "abort": "the peer sometimes stops in the middle of a message, and the device must recover for the next one",
}
N = {"send": 7, "receive": 7, "ask": 17, "serve": 19}


def spread(rng, names, n):
    """n picks, every name as often as possible the same number of times, in random order"""
    names = list(names)
    rng.shuffle(names)
    out = (names * (n // len(names) + 1))[:n]
    rng.shuffle(out)
    return out


def rows():
    rng = random.Random("lyrebird-invented-grid-v1")
    out = []
    for flow, n in N.items():
        clocks = {"send": ["device-clock", "async", "self-clocked", "multi-wire", "handshake"],
                  "receive": ["peer-clock", "async", "self-clocked", "multi-wire", "handshake"]}.get(flow, list(CLOCK))
        two_way = flow in ("ask", "serve")
        cols = {
            "clock": spread(rng, clocks, n),
            "wiring": spread(rng, WIRING, n) if two_way else ["separate"] * n,
            "check": spread(rng, CHECK, n),
            "deadline": spread(rng, ["fast", "medium"], n) if two_way else ["none"] * n,
            "errors": spread(rng, {"send": ["none"], "receive": ["none", "flag", "abort"],
                                   "ask": ["none", "resend", "timeout", "flag"],
                                   "serve": ["silent", "error-reply", "abort", "none"]}[flow], n),
        }
        for i in range(n):
            r = {"flow": flow, **{k: v[i] for k, v in cols.items()}}
            if r["check"] == "none" and r["errors"] in ("flag", "silent", "error-reply"):
                r["check"] = rng.choice(["parity", "sum", "crc", "mixed"])     # damage must be recognisable
            out.append(r)
    rng.shuffle(out)
    return [{"id": f"p{i:02d}", **r} for i, r in enumerate(out, 1)]


def main():
    legend = {"flow": FLOW, "clock": CLOCK, "wiring": WIRING, "check": CHECK, "deadline": DEADLINE, "errors": ERRORS}
    text = json.dumps({"legend": legend, "rows": rows()}, indent=1) + "\n"
    if "--check" in sys.argv:
        sys.exit(OUT.read_text(encoding="utf-8") != text)
    OUT.write_text(text, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
