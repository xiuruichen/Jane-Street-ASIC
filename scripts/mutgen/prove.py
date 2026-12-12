#!/usr/bin/env python3
"""Equivalence prover for mutation survivors (companion of mutgen.py).

  prove.py check --plan plan.json --id ID [--method netlist|equiv|both]
  prove.py batch --plan plan.json --results DIR [--method ...]     every survivor that is not in classified.json

Methods (a mutant is proven equivalent only if one of them says so, for every parameter set of the module):
  netlist : the mutant and the original are elaborated (yosys-slang), flattened and cleaned
            (`prep; flatten; opt_clean -purge`); the written netlists are byte identical. This proves a mutant
            that only touches logic with no fanout (an `unused_ok` lint sink, a dead wire), and mutants the
            optimiser folds to the same netlist.
  equiv   : yosys equiv_make/equiv_simple/equiv_induct on the flattened designs (same-name registers are matched,
            so this is a proof of identical register and output behaviour, by induction). Sound; may fail to
            prove an equivalent mutant (then it is reported "unproven", never "equivalent").
Parameter sets come from config.MODULES[m]["prove_params"] (default one set: the module defaults).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import config  # noqa: E402

ROOT = HERE.parents[1]


def mutated_text(m: dict) -> str:
    src = (ROOT / m["file"]).read_text()
    assert hashlib.sha1(src.encode()).hexdigest() == m["src_sha"], "plan is stale for " + m["file"]
    return src[:m["start"]] + m["repl"] + src[m["end"]:]


def yosys(script: str, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["yosys", "-q", "-p", script], cwd=cwd, capture_output=True, text=True, timeout=1800)


def files_for(mod: str, d: Path, text: str | None, tag: str) -> list[str]:
    cfg = config.MODULES[mod]
    out = []
    for f in cfg["lint"]:
        if f == cfg["file"] and text is not None:
            p = d / f"{tag}_{Path(f).name}"
            p.write_text(text)
            out.append(str(p))
        else:
            out.append(str(ROOT / f))
    return out


def gparams(ps: dict) -> str:
    return " ".join(f"-G {k}={v}" for k, v in ps.items())


def prove_netlist(m: dict, ps: dict, d: Path) -> tuple[bool, str]:
    sums = []
    for tag, text in (("gold", None), ("mut", mutated_text(m))):
        fl = files_for(m["module"], d, text, tag)
        top = config.MODULES[m["module"]]["top"]
        out = d / f"{tag}.v"
        r = yosys(f"plugin -i slang; read_slang --top {top} {gparams(ps)} {' '.join(fl)}; prep -top {top}; "
                  f"flatten; opt_clean -purge; write_verilog -noattr {out}", d)
        if r.returncode:
            return False, f"yosys failed ({tag}): {(r.stdout + r.stderr)[-200:]}"
        sums.append(hashlib.md5(out.read_bytes()).hexdigest())
    return sums[0] == sums[1], f"netlist md5 gold={sums[0]} mutant={sums[1]}"


def prove_equiv(m: dict, ps: dict, d: Path) -> tuple[bool, str]:
    top = config.MODULES[m["module"]]["top"]
    outs = {}
    for tag, text in (("gold", None), ("mut", mutated_text(m))):
        fl = files_for(m["module"], d, text, tag)
        o = d / f"{tag}.il"
        r = yosys(f"plugin -i slang; read_slang --top {top} {gparams(ps)} {' '.join(fl)}; prep -top {top}; "
                  f"flatten; opt_clean -purge; rename {top} {tag}; write_rtlil {o}", d)
        if r.returncode:
            return False, f"yosys failed ({tag}): {(r.stdout + r.stderr)[-200:]}"
        outs[tag] = o
    r = yosys(f"read_rtlil {outs['gold']}; read_rtlil {outs['mut']}; equiv_make gold mut eq; hierarchy -top eq; "
              f"async2sync; equiv_simple -seq 4; equiv_induct -seq 4; equiv_status -assert", d)
    return r.returncode == 0, "equiv_induct " + ("proved" if r.returncode == 0 else "not proved")


def prove(m: dict, method: str) -> tuple[str, str]:
    """-> (verdict, detail); verdict in netlist | equiv | unproven."""
    sets = config.MODULES[m["module"]].get("prove_params", [{}])
    d = Path(tempfile.mkdtemp(prefix="prove_"))
    try:
        for name, fn in (("netlist", prove_netlist), ("equiv", prove_equiv)):
            if method not in (name, "both"):
                continue
            res = [fn(m, ps, d) for ps in sets]
            if all(ok for ok, _ in res):
                return name, "; ".join(f"{ps or 'defaults'}: {t}" for ps, (_, t) in zip(sets, res))
        return "unproven", ""
    finally:
        shutil.rmtree(d, ignore_errors=True)


def stub(m: dict, verdict: str, detail: str) -> dict:
    how = ("the elaborated, flattened and cleaned netlists (yosys-slang `prep; flatten; opt_clean -purge`, "
           "`write_verilog -noattr`) are byte identical to the original's" if verdict == "netlist" else
           "yosys equiv_make/equiv_simple/equiv_induct proves the mutant and the original equivalent")
    return dict(id=m["id"], **{"class": "equivalent"},
                reason=f"{m['file']}:{m['line']} `{m['orig'].strip()[:60]}` -> `{m['repl'].strip()[:40]}`: {how} "
                       f"(scripts/mutgen/prove.py, {detail}).")


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for n in ("check", "batch"):
        p = sub.add_parser(n)
        p.add_argument("--plan", required=True)
        p.add_argument("--method", default="both", choices=["netlist", "equiv", "both"])
        if n == "check":
            p.add_argument("--id", required=True)
        else:
            p.add_argument("--results", required=True)
            p.add_argument("--out", help="write the proven stubs here (json list)")
    a = ap.parse_args()
    plan = json.loads(Path(a.plan).read_text())
    byid = {m["id"]: m for m in plan["mutants"]}
    if a.cmd == "check":
        v, d = prove(byid[a.id], a.method)
        print(json.dumps(stub(byid[a.id], v, d) if v != "unproven" else dict(id=a.id, verdict="unproven"), indent=1))
        return 0 if v != "unproven" else 1
    cls = {c["id"] for c in json.loads((HERE / "classified.json").read_text())}
    surv = []
    for f in sorted(Path(a.results).rglob("*.jsonl")):
        for line in f.read_text().splitlines():
            r = json.loads(line) if line.strip() else {}
            if r.get("status") == "survived" and r["id"] not in cls:
                surv.append(r["id"])
    stubs, left = [], []
    for i in surv:
        v, d = prove(byid[i], a.method)
        print(i, v, flush=True)
        (stubs if v != "unproven" else left).append(stub(byid[i], v, d) if v != "unproven" else i)
    if a.out:
        Path(a.out).write_text(json.dumps(stubs, indent=1))
    print(f"proven {len(stubs)}, unproven {len(left)}: {left}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
