"""Prove the same obligations again with another solver: Yices, one obligation at a time, nothing shared between them.

usage: sat.py GOLD.json GATE.json STATE_MAP.json WORKDIR [--x 0|free|defined] [--jobs N] [--only UNPROVED.json]

An obligation whose two sides are the same signal needs no solver and is counted apart. --only takes the file that
prove.py writes and looks for a counterexample to each obligation in it.
"""
import collections
import json
import multiprocessing
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from miter import build  # noqa: E402

PROB, WORK = {}, "."


def cnf(which, k):
    logic, (_, _, left, right) = PROB[which]

    def res(s):
        while s in logic and logic[s][0] == "$_BUF_":
            s = logic[s][1][0]
        return s
    ids, out = {}, []

    def var(s):
        return ids.setdefault(res(s), len(ids) + 1)

    def both(o, a, b):   # o = a and b
        out.extend([(-o, a), (-o, b), (o, -a, -b)])
    left, right = res(left), res(right)
    if left == right:
        return None
    todo, seen = [left, right], {left, right}
    while todo:
        s = todo.pop()
        o = var(s)
        if s in ("c0", "c1"):
            out.append((o if s == "c1" else -o,))
            continue
        if s not in logic:
            continue
        t, ins = logic[s]
        v = [var(i) for i in ins]
        for i in map(res, ins):
            if i not in seen:
                seen.add(i)
                todo.append(i)
        a, b = v[0], v[1] if len(v) > 1 else 0
        if t == "$_NOT_":
            out += [(o, a), (-o, -a)]
        elif t in ("$_XOR_", "$_XNOR_"):
            q = o if t == "$_XOR_" else -o
            out += [(-q, a, b), (-q, -a, -b), (q, -a, b), (q, a, -b)]
        elif t == "$_MUX_":
            out += [(-o, v[2], a), (o, v[2], -a), (-o, -v[2], b), (o, -v[2], -b)]
        else:
            both(*{"$_AND_": (o, a, b), "$_NAND_": (-o, a, b), "$_OR_": (-o, -a, -b), "$_NOR_": (o, -a, -b),
                   "$_ANDNOT_": (o, a, -b), "$_ORNOT_": (-o, -a, b)}[t])
    x, y = var(left), var(right)
    out += [(x, y), (-x, -y)]
    return f"p cnf {len(ids)} {len(out)}\n" + "".join(" ".join(map(str, c)) + " 0\n" for c in out)


def solve(job):
    which, k = job
    logic, points = PROB[which]
    PROB["one"] = (logic, points[k])
    text = cnf("one", k)
    if text is None:
        return which, k, "same signal"
    p = f"{WORK}/{os.getpid()}.cnf"
    with open(p, "w") as f:
        f.write(text)
    try:
        r = subprocess.run(["yices-sat", p], capture_output=True, text=True, timeout=900).stdout.split()
    except subprocess.TimeoutExpired:
        r = ["timeout"]
    os.remove(p)
    return which, k, r[0] if r else "no answer"


def run(gold, gate, state_map, work, xmode="0", jobs=4, only=None):
    global WORK
    WORK = work
    main, reset, _, _ = build(gold, gate, state_map, xmode)
    todo = []
    for name, p in (("main", main), ("reset", reset)):
        PROB[name] = ({o: (t, i) for o, t, i in p["logic"]}, p["points"])
        todo += [(name, k) for k in (range(len(p["points"])) if only is None else only[name])]
    with multiprocessing.get_context("fork").Pool(jobs) as pool:
        return [(PROB[w][1][k][:2], r) for w, k, r in pool.imap_unordered(solve, todo, chunksize=8)]


if __name__ == "__main__":
    a = sys.argv[1:]
    opt = {k: a[a.index(k) + 1] if k in a else d for k, d in (("--x", "0"), ("--jobs", "4"), ("--only", None))}
    res = run(*a[:4], opt["--x"], int(opt["--jobs"]), json.load(open(opt["--only"])) if opt["--only"] else None)
    n = collections.Counter(r for _, r in res)
    for p, r in res:
        if r not in ("unsat", "same signal"):
            print(f"  {r}: {': '.join(p)}")
    good = n["unsat"] + n["same signal"]
    print(f"Yices: {'PROVED' if good == len(res) else 'NOT PROVED'}, {good} of {len(res)} obligations "
          f"({n['unsat']} by the solver, {n['same signal']} with the same signal on both sides)")
    sys.exit(good != len(res))
