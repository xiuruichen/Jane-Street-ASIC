"""Makes docs/process/invented-round/seal.json: the hashes of every sealed file, the discards, and the draw round.

    python seal.py LAB_DIR
"""
import hashlib
import json
import sys
import time
from pathlib import Path

GENESIS, PERIOD, ROUND = 1692803367, 3, 35139412        # drand quicknet; the round named in procedure.md
MARGIN = 15 * 60

lab = Path(sys.argv[1])
out = Path(__file__).resolve().parents[3] / "docs/process/invented-round/seal.json"
while GENESIS + (ROUND - 1) * PERIOD - time.time() < MARGIN:
    ROUND += 6 * 3600 // PERIOD
sealed, discarded, repairs = {}, {}, {}
for d in sorted(lab.glob("p[0-9][0-9]")):
    state = json.loads((d / "state.json").read_text()) if (d / "state.json").exists() else {}
    s = lab / "sealed" / d.name
    if s.exists():
        sealed[d.name] = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(s.iterdir()) if f.is_file()}
        repairs[d.name] = state["repairs"]
    else:
        discarded[d.name] = state.get("discarded") or sys.exit(f"{d.name} is not finished")
due = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(GENESIS + (ROUND - 1) * PERIOD))
out.write_text(json.dumps({"drand_round": ROUND, "due": due, "sealed": sealed, "repairs_before_seal": repairs,
                           "discarded": discarded}, indent=1) + "\n", encoding="utf-8", newline="\n")
print(len(sealed), "sealed,", discarded, "draw", ROUND, due)
