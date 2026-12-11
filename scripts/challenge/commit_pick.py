#!/usr/bin/env python3
"""Commit to a protocol pick without revealing it (hash commitment with a nonce).

    python scripts/challenge/commit_pick.py --pick "Sony SIRC IR" --reveal-out reveal.json
    -> prints the commit (64 hex chars). Publish ONLY the commit, for example as a GitHub
       issue comment. Keep reveal.json private until the reveal.

commit = SHA-256( b"lyrebird-pick-v1|" + nonce_hex + b"|" + pick_utf8 )

The nonce (16 random bytes by default) stops anyone from guessing a short pick by
hashing candidate names. verify_pick.py checks a reveal against the published commit.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import secrets
import sys
from pathlib import Path

PREFIX = b"lyrebird-pick-v1|"


def commitment(pick: str, nonce_hex: str) -> str:
    bytes.fromhex(nonce_hex)            # reject non-hex nonces
    return hashlib.sha256(PREFIX + nonce_hex.lower().encode() + b"|" + pick.encode("utf-8")).hexdigest()


def new_nonce(nbytes: int = 16) -> str:
    return secrets.token_hex(nbytes)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pick", required=True, help="protocol name(s), free text")
    ap.add_argument("--nonce", help="hex nonce (default: 16 random bytes)")
    ap.add_argument("--reveal-out", type=Path, default=Path("reveal.json"))
    a = ap.parse_args(argv)
    nonce = (a.nonce or new_nonce()).lower()
    c = commitment(a.pick, nonce)
    a.reveal_out.write_text(json.dumps({"pick": a.pick, "nonce": nonce, "commit": c}, indent=2) + "\n",
                            encoding="utf-8", newline="\n")
    print(c)
    print(f"reveal saved to {a.reveal_out}: keep it private until the reveal", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
