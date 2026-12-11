#!/usr/bin/env python3
"""Verify a revealed pick against the commit published before the reveal.

    python scripts/challenge/verify_pick.py --commit <64 hex> --reveal reveal.json
    python scripts/challenge/verify_pick.py --commit <64 hex> --pick "Sony SIRC IR" --nonce <hex>

Exit 0 if SHA-256(b"lyrebird-pick-v1|" + nonce + b"|" + pick) equals the commit.
"""
from __future__ import annotations

import argparse
import hmac
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from commit_pick import commitment  # noqa: E402


def verify(commit: str, pick: str, nonce: str) -> bool:
    return hmac.compare_digest(commitment(pick, nonce), commit.strip().lower())


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--commit", required=True)
    ap.add_argument("--reveal", type=Path)
    ap.add_argument("--pick")
    ap.add_argument("--nonce")
    a = ap.parse_args(argv)
    if a.reveal:
        r = json.loads(a.reveal.read_text(encoding="utf-8"))
        pick, nonce = r["pick"], r["nonce"]
    elif a.pick is not None and a.nonce:
        pick, nonce = a.pick, a.nonce
    else:
        ap.error("give --reveal, or both --pick and --nonce")
    ok = verify(a.commit, pick, nonce)
    print(f"pick {pick!r}: " + ("MATCHES the commit" if ok else "does NOT match the commit"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
