"""Merge the gl_shadow reports into one table per firmware program; exit 1 on any difference."""
import argparse
import collections
import hashlib
import json
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("reports", nargs="+")
ap.add_argument("--netlist", required=True)
ap.add_argument("--commit", required=True)
ap.add_argument("--md", required=True)
a = ap.parse_args()

rows = [json.loads(line) for p in a.reports for line in Path(p).read_text().splitlines()]
counts = [r["count"] for r in rows if "count" in r]
rows = [r for r in rows if "count" not in r]
stepped = sum(c["stepped"] for c in counts)
lost = stepped - sum(r["new"] for r in rows)
ok = [r for r in rows if r["result"] == "ok"]
back = [r for r in rows if r["result"].startswith("backdoor")]
ctl = [r for r in rows if r["result"].startswith("control")]
bad = [r for r in rows if r not in ok and r not in back and r not in ctl]
per = collections.defaultdict(lambda: [set(), 0, 0])
for r in ok:
    for f in r["firmware"]:
        per[f][0].add(r["test"])
        per[f][1] += 1
        per[f][2] += r["new"]
have = {p.name for p in Path(__file__).resolve().parents[2].glob("sw/firmware/*.pasm")}
commit = json.loads(Path(a.commit).read_text())
sha = hashlib.sha256(Path(a.netlist).read_bytes()).hexdigest()
clks = sum(r["new"] for r in ok)      # a fixture chip replayed again for a later test adds only its new clocks
out = ["# Firmware on the signed-off netlist", "",
       f"- Netlist: sha256 `{sha}`, built from commit `{commit.get('commit', commit)}`.",
       f"- {len(ok)} chip runs from {len({r['test'] for r in ok})} tests match the golden model on every output pin at "
       f"every clock: {clks:,} clocks ({clks / 60e6:.2f} s of chip time at 60 MHz).",
       f"- {len(have & set(per))} of {len(have)} firmware files ran.",
       f"- {len(bad)} runs differ. {len(back)} runs could not be replayed (the test changes the model behind its pins, "
       "or uses another engine count).",
       f"- {len(ctl)} control run(s) with a fault planted in the model: the netlist differs, as it must.",
       f"- Every clock is accounted for: the tests ran {stepped:,} clocks on model chips. {clks:,} match, "
       f"{sum(r['new'] for r in back):,} are in the runs that could not be replayed, "
       f"{sum(r['new'] for r in ctl):,} are in control runs, {sum(r['new'] for r in bad):,} are in runs that differ "
       f"and {lost:,} are missing.", "",
       "| Firmware | Tests | Chip runs | Clocks |", "|---|---:|---:|---:|"]
out += [f"| `{f}` | {len(t)} | {c} | {n:,} |" for f, (t, c, n) in sorted(per.items())]
mod = [r for r in ok if not r["firmware"]]
out += [f"| programs a test builds from changed source: planted faults and their controls | {len({r['test'] for r in mod})} | {len(mod)} | "
        f"{sum(r['new'] for r in mod):,} |", "",
        "A run with a different program on each engine counts in two rows, so the rows add up to more than the totals above."]
if have - set(per):
    out += ["", "Not run on the netlist: " + ", ".join(f"`{f}`" for f in sorted(have - set(per))) + "."]
if back:
    out += ["", "## Not replayable", ""] + [f"- `{r['test']}`: {r['result']}" for r in back]
if ctl:
    out += ["", "## Controls", ""] + [f"- `{r['test']}`: {r['result']}" for r in ctl]
if bad:
    out += ["", "## Differences", ""] + [f"- `{r['test']}` {r['firmware']}: {r['result']}" for r in bad]
text = "\n".join(out) + "\n"
Path(a.md).write_text(text)
print(text)
raise SystemExit(bool(bad) or not ok or lost != 0 or not counts)
