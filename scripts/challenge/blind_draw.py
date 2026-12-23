#!/usr/bin/env python3
"""Draw the blind round from public randomness (drand quicknet), reproducibly.

    python scripts/challenge/blind_draw.py                 # fetch the committed round and print the draw
    python scripts/challenge/blind_draw.py --randomness <64 hex>   # offline, with a known value

The pool, the strata, the sample size and the round number are in docs/process/blind-round/pool.json, committed
before the round was published. Order: ascending SHA-256("lyrebird-blind-v1|" + randomness + "|" + decoder).
Every "wire" entry is attempted; the first `device_sample` of the "device" entries in that order are attempted.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import urllib.request
from pathlib import Path

POOL = Path(__file__).resolve().parents[2] / "docs/process/blind-round/pool.json"
URL = "https://api.drand.sh/{chain}/public/{round}"


def order(names, randomness: str) -> list[str]:
    if len(bytes.fromhex(randomness)) != 32:
        raise ValueError("randomness must be 32 bytes of hex")
    return sorted(names, key=lambda n: hashlib.sha256(
        f"lyrebird-blind-v1|{randomness.lower()}|{n}".encode()).hexdigest())


def draw(pool: dict, randomness: str) -> dict[str, list[str]]:
    device = order(pool["eligible"]["device"], randomness)
    return {"wire": order(pool["eligible"]["wire"], randomness), "device": device[:pool["device_sample"]]}


def fetch(pool: dict) -> str:
    url = URL.format(chain=pool["drand"]["chain_hash"], round=pool["drand"]["round"])
    with urllib.request.urlopen(url, timeout=20) as r:
        beacon = json.load(r)
    if beacon["round"] != pool["drand"]["round"]:
        raise SystemExit("the beacon returned another round")
    if hashlib.sha256(bytes.fromhex(beacon["signature"])).hexdigest() != beacon["randomness"]:
        raise SystemExit("randomness is not SHA-256 of the signature")
    return beacon["randomness"]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--randomness")
    args = ap.parse_args()
    pool = json.loads(POOL.read_text(encoding="utf-8"))
    rnd = args.randomness or fetch(pool)
    print(json.dumps({"round": pool["drand"]["round"], "randomness": rnd, **draw(pool, rnd)}, indent=2))


if __name__ == "__main__":
    main()
