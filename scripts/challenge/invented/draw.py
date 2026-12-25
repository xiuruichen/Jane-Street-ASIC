#!/usr/bin/env python3
"""Draw the invented round, check the seal, publish the drawn sheets and hand them to the author.

    python scripts/challenge/invented/draw.py SEALED_DIR [--author AUTHOR_DIR] [--dry-run HEX]

SEALED_DIR/<id>/ holds the sealed files. The hashes, the round number and the grid are in docs/process/invented-round.
Writes draw.json and sheets/<id>.md there, and copies the sheets and the order to AUTHOR_DIR.
"""
import argparse
import hashlib
import json
import shutil
import urllib.request
from pathlib import Path

ROUND_DIR = Path(__file__).resolve().parents[3] / "docs/process/invented-round"
URL = "https://api.drand.sh/52db9ba70e0cc0f6eaf7803dd07447a1f5477735fd3f661792ba94600c84e971/public/{}"
TWO_WAY, ONE_WAY = 22, 10


def order(ids, randomness):
    return sorted(ids, key=lambda i: hashlib.sha256(f"lyrebird-invented-v1|{randomness}|{i}".encode()).hexdigest())


def draw(ids, randomness):
    flow = {r["id"]: r["flow"] for r in json.loads((ROUND_DIR / "grid.json").read_text(encoding="utf-8"))["rows"]}
    ranked = order(ids, randomness)
    two = [i for i in ranked if flow[i] in ("ask", "serve")][:TWO_WAY]
    one = [i for i in ranked if flow[i] not in ("ask", "serve")][:ONE_WAY]
    return [i for i in ranked if i in two or i in one]


def fetch(number):
    with urllib.request.urlopen(URL.format(number), timeout=20) as r:       # refused by drand before the round is due
        beacon = json.load(r)
    if beacon["round"] != number or hashlib.sha256(bytes.fromhex(beacon["signature"])).hexdigest() != beacon["randomness"]:
        raise SystemExit("the beacon does not check out")
    return beacon["randomness"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sealed", type=Path)
    ap.add_argument("--author", type=Path)
    ap.add_argument("--dry-run", metavar="HEX", help="print the draw for a made-up value, write nothing")
    a = ap.parse_args()
    seal = json.loads((ROUND_DIR / "seal.json").read_text(encoding="utf-8"))
    for pid, files in seal["sealed"].items():
        for name, want in files.items():
            if hashlib.sha256((a.sealed / pid / name).read_bytes()).hexdigest() != want:
                raise SystemExit(f"{pid}/{name} is not the sealed file")
    rnd = a.dry_run or fetch(seal["drand_round"])
    drawn = draw(seal["sealed"], rnd)
    result = {"drand_round": seal["drand_round"], "randomness": rnd, "drawn": drawn}
    print(json.dumps(result, indent=1))
    if a.dry_run:
        return
    (ROUND_DIR / "draw.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8", newline="\n")
    targets = [ROUND_DIR / "sheets"] + ([a.author / "sheets"] if a.author else [])
    for t in targets:
        t.mkdir(exist_ok=True)
        for pid in drawn:
            shutil.copyfile(a.sealed / pid / "sheet.md", t / f"{pid}.md")
    if a.author:
        (a.author / "order.txt").write_text("\n".join(drawn) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
