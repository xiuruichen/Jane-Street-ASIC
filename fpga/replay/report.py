"""Join the gate-level reports, the recorded vectors and the board's results into one table per firmware program.

    python report.py --reports gl-*.jsonl --vectors DIR... --results board.jsonl --md OUT.md

Every chip run that the gate-level simulation accepted must have a replay file, and the board must have matched it. The
number of runs must be --runs, so that a missing report is noticed. A report may hold no other results than accepted
runs, planted faults and runs that only the model can do ("backdoor"). The runs with planted faults (vectors/wrong) must
differ on the board. Each must be known as planted: its test reports it, or an accepted run has the same inputs, length
and seed. Exit status 1 otherwise.
"""
import argparse
import collections
import hashlib
import json
import sys
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("--reports", nargs="+", required=True)
ap.add_argument("--vectors", nargs="+", required=True)
ap.add_argument("--results", nargs="+", required=True)
ap.add_argument("--md", required=True)
ap.add_argument("--runs", type=int, default=1476, help="accepted chip runs there must be")
ap.add_argument("--note", default="", help="one line on board, bitstream and clock")
a = ap.parse_args()

rows = [r for p in a.reports for line in Path(p).read_text().splitlines() if "test" in (r := json.loads(line))]
by_seed, wrong, twins = {}, {}, set()
for d in map(Path, a.vectors):
    for line in (d / "index.txt").read_text().splitlines():
        name, _, seed = line.split()
        by_seed[int(seed)] = name
        twins.add((name.split("-", 1)[1], int(seed)))
    if (d / "wrong" / "index.txt").exists():
        for line in (d / "wrong" / "index.txt").read_text().splitlines():
            name, _, seed = line.split()
            wrong[name] = int(seed)
board = {}
for p in a.results:
    for line in Path(p).read_text().splitlines():
        r = json.loads(line)
        if board.get(r["file"], r)["verdict"] == r["verdict"]:
            board[r["file"]] = r
        else:
            board[r["file"]] = r | {"verdict": "repeats of this trace disagree"}

ok, problems, planted = [], [], set()
for r in rows:
    seed = int(hashlib.sha256(f"{r['test']}#{r['chip']}".encode()).hexdigest()[:7], 16) + 1
    if r["result"].startswith("control:"):
        planted.add(seed)
    if r["result"].startswith(("control:", "backdoor:")):
        continue
    if r["result"] != "ok":
        problems.append(f"{r['test']} chip {r['chip']}: gate-level simulation says {r['result']}")
        continue
    b = board.get(by_seed.get(seed), {"verdict": "not replayed"})
    if b["verdict"] == "ok" and b["clks"] == r["clks"]:
        ok.append((r, b))
    else:
        problems.append(f"{r['test']} chip {r['chip']}: {b['verdict']}")
caught = [n for n in wrong if board.get(n, {}).get("verdict") == "DIFFERS"]
problems += [f"planted fault {n}: {board.get(n, {}).get('verdict', 'not replayed')}" for n in wrong if n not in caught]
problems += [f"{n} was rejected by the gate-level simulation and is no known planted fault" for n, seed in wrong.items()
             if seed not in planted and (n.split("-", 1)[1], seed) not in twins]
if len(ok) != a.runs:
    problems.append(f"{len(ok)} chip runs, expected {a.runs}")
per = collections.defaultdict(lambda: [set(), 0, 0])
for r, _ in ok:
    for f in r["firmware"] or ["programs a test builds from changed source"]:
        per[f][0].add(r["test"])
        per[f][1] += 1
        per[f][2] += r["new"]
files = {b["file"]: b for _, b in ok}
named = sum(f.endswith(".pasm") for f in per)
whole = [b for b in files.values() if not b["pauses"]]
out = ["# The final netlist on an FPGA", "", a.note, "",
       f"- {len(ok):,} chip runs, {sum(r['new'] for r, _ in ok):,} clocks, {named} firmware files: every output pin on "
       "every clock equals the golden model, compared through a CRC-64.",
       f"- {len(files):,} different pin traces were played, {sum(b['clks'] for b in files.values()):,} clocks. "
       f"{len(whole):,} of them ran without a pause of the clock.",
       f"- Controls: {len(caught)} of {len(wrong)} traces with a planted fault differ, as they must.",
       f"- {len(problems)} problems.", "", "| Firmware | Tests | Chip runs | Clocks |", "|---|---:|---:|---:|"]
out += [f"| `{f}` | {len(t)} | {c} | {n:,} |" for f, (t, c, n) in sorted(per.items())]
out += ["", "## Problems", ""] * bool(problems) + [f"- {p}" for p in problems]
Path(a.md).write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")
print("\n".join(out[:8]))
sys.exit(bool(problems) or not ok or not wrong)
