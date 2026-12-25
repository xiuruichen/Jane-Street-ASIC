"""Prove the obligations of miter.py with ABC and count them.

usage: prove.py DIR [LABEL]     reads DIR/{main,reset}.blif and DIR/points.json, writes DIR/unproved.json

ABC's SAT sweeping (&fraig -x) replaces every output it proves constant. An obligation counts as proved only if its output
is the constant 0 in the result. Everything else is reported by name, and the exit code is 1.
"""
import collections
import json
import subprocess
import sys


def prove(d):
    left, total = {}, {}
    for name, points in json.load(open(f"{d}/points.json")).items():
        r = subprocess.run(["yosys-abc", "-c", f"read_blif {d}/{name}.blif; strash; &get; &fraig -x; &put; "
                            f"write_aiger {d}/{name}.aig"], capture_output=True, text=True)
        if r.returncode or "rror" in r.stdout + r.stderr:
            raise SystemExit(f"ABC failed: {r.stdout[-500:]} {r.stderr[-500:]}")
        with open(f"{d}/{name}.aig", "rb") as f:
            head = f.readline().split()
            if head[0] != b"aig" or int(head[3]) != 0 or int(head[4]) != len(points):
                raise SystemExit(f"unexpected AIGER header {head}")
            out = [f.readline().strip() for _ in points]
        left[name] = [k for k, o in enumerate(out) if o != b"0"]
        total[name] = points
    json.dump(left, open(f"{d}/unproved.json", "w"))
    return left, total


if __name__ == "__main__":
    left, total = prove(sys.argv[1])
    label, bad = sys.argv[2] if len(sys.argv) > 2 else sys.argv[1], 0
    for name, points in total.items():
        allc, badc = collections.Counter(p[0] for p in points), collections.Counter(points[k][0] for k in left[name])
        for c, n in allc.items():
            print(f"  {c:18} {n - badc[c]:5} of {n:5}")
        for k in left[name][:50]:
            print(f"  NOT PROVED: {': '.join(points[k])}")
        bad += len(left[name])
    n = sum(map(len, total.values()))
    print(f"{label}: {'PROVED' if not bad else 'NOT PROVED'}, {n - bad} of {n} obligations")
    sys.exit(bool(bad))
