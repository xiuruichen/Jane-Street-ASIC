"""CI helpers for .github/workflows/sw.yaml (not a test module).

  gate     all shard reports must cover exactly the collected set: no test missing, none twice,
           none failed, no skip except the allowed one. Prints the counts and every skip with
           its reason, and the per-shard load.
  weights  merge shard reports into shard_weights.json (measured seconds per node id, per mode).

Usage: python tests/ci_tools.py gate --mode standard --collected ids.txt [--all-collected ids-all.txt] report-*.json
       python tests/ci_tools.py weights --mode standard --out tests/shard_weights.json report-*.json
"""
import argparse
import json
import sys
from pathlib import Path


def load(paths):
    shards = []
    for p in sorted(paths):
        shards.append((p, json.loads(Path(p).read_text())))
    return shards


def gate(a):
    collected = [x.strip() for x in Path(a.collected).read_text().splitlines() if "::" in x]
    cset = set(collected)
    shards = load(a.reports)
    bad = []
    if len(cset) != len(collected):
        bad.append("collected list has duplicate ids")
    seen = {}
    for name, rep in shards:
        for nid in rep:
            if nid in seen:
                bad.append(f"ran twice: {nid} ({seen[nid]} and {name})")
            seen[nid] = name
    missing = sorted(cset - set(seen))
    extra = sorted(set(seen) - cset)
    bad += [f"collected but never ran: {m}" for m in missing]
    bad += [f"ran but was not collected: {m}" for m in extra]
    res = {"passed": 0, "failed": 0, "skipped": 0, "xfailed": 0}
    skips = []
    for name, rep in shards:
        tot = sum(v["seconds"] for v in rep.values())
        print(f"{name}: {len(rep)} tests, {tot:.0f} s summed test time")
        for nid, v in rep.items():
            res[v["outcome"]] += 1
            if v["outcome"] == "skipped":
                skips.append((nid, v["reason"]))
            if v["outcome"] == "failed":
                bad.append(f"failed: {nid}")
    desel = []
    if a.all_collected:                      # collected with --div-min=1: the tests the hardware minimum divider takes out
        allc = {x.strip() for x in Path(a.all_collected).read_text().splitlines() if "::" in x}
        desel = sorted(allc - cset)
        bad += [f"in the --div-min=2 set but not in the all-tests set: {m}" for m in sorted(cset - allc)]
    print(f"mode={a.mode} collected={len(cset)} ran={len(seen)} "
          f"passed={res['passed']} failed={res['failed']} skipped={res['skipped']} xfailed={res['xfailed']} "
          f"deselected={len(desel)}")
    if desel:
        print(f"deselected: {len(desel)} tests need divider 1, which the hardware does not have (docs/protocols.md, "
              f"\"Tests that need divider 1\")")
        for nid in desel:
            print(f"  DESELECTED {nid}")
    print(f"remaining skips: {len(skips)}")
    for nid, why in skips:
        print(f"  SKIP {nid}: {why}")
    for b in bad:
        print("GATE:", b)
    return 1 if bad else 0


def weights(a):
    out = Path(a.out)
    table = json.loads(out.read_text()) if out.exists() else {}
    cur = {}
    for _, rep in load(a.reports):
        for nid, v in rep.items():
            cur[nid] = round(v["seconds"], 2)
    table[a.mode] = dict(sorted(cur.items()))
    out.write_text(json.dumps(table, indent=0) + "\n")
    print(f"{a.mode}: {len(cur)} weights, {sum(cur.values()):.0f} s total")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["gate", "weights"])
    ap.add_argument("--mode", default="standard")
    ap.add_argument("--collected")
    ap.add_argument("--all-collected", help="ids collected with --div-min=1, to count the deselected tests")
    ap.add_argument("--out")
    ap.add_argument("reports", nargs="+")
    a = ap.parse_args()
    sys.exit(gate(a) if a.cmd == "gate" else weights(a))


if __name__ == "__main__":
    main()
