"""Adds up the JSON reports of a chip-random run. usage: summary.py DIR

Exits 1 if a campaign failed, a planted fault was missed without a listed reason, or a report is missing.
"""
import json
import sys
from collections import Counter
from pathlib import Path

d = Path(sys.argv[1])
bad = False
for part in ("random", "isolation", "directed"):
    files = sorted(d.glob(f"report-{part}-*.json"))
    tot, fails = Counter(), []
    for f in files:
        res = json.loads(f.read_text())
        tot.update(res["totals"])
        fails += res["fails"]
    print(f"== {part}: {len(files)} reports, {len(fails)} failures")
    for k in sorted(tot):
        print(f"  {k}: {tot[k]:,}")
    for x in fails[:50]:
        print("  FAIL", x)
    bad |= bool(fails) or len(files) != 8

rows = [r for f in sorted(d.glob("report-fault-*.json")) for r in json.loads(f.read_text())]
print(f"== planted faults: {len(rows)} reports")
for r in rows:
    if "pairs" in r:
        hit = bool(r["pairs_that_show_it"])
        text = f"isolation {r['pairs_that_show_it']} of {r['pairs']} pairs, first {r['first']}"
    else:
        hit = bool(r["lockstep"] or r["scoreboard"])
        text = f"lockstep {r['lockstep'] or 'no'}, scoreboard {r['scoreboard'] or 'no'}"
    print(f"  {r['name']:20} {'caught' if hit else 'NOT CAUGHT'}  {text}  {r['hidden'] or ''}")
    bad |= hit == bool(r["hidden"])
sys.exit(bad)
