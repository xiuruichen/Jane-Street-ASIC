#!/usr/bin/env python3
"""RTL mutation campaign driver (MC1).

  mutgen.py plan   --out plan.json [--modules a,b] [--seed N] [--jobs N]   generate + lint-validate the mutants
  mutgen.py run    --plan plan.json --shard I --shards N --out res.jsonl   check one shard (sequential)
  mutgen.py report --plan plan.json --results DIR --out-md summary.md      aggregate the kill table

Generation is deterministic (seeded). A mutant is a list of text edits of one file of rtl/ with a content based id
(module:op:hash), so a triage entry in classified.json survives line shifts. Run from the repo root with the oss-cad
suite on PATH and the venv active. `run` mutates the tree in place and always restores the file.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import config  # noqa: E402
from sv_mutate import apply_site, find_sites, site_id  # noqa: E402

ROOT = HERE.parents[1]
OPS = ["binop", "redswap", "notdrop", "const_inc", "const_dec", "const_flip", "stuck0", "stuck1", "use0", "use1",
       "cond_neg", "cond_true", "cond_false", "tern_neg", "tern_swap", "drop"]


def lint_ok(module: str, mutated: str, tmp: Path) -> bool:
    cfg = config.MODULES[module]
    d = Path(tempfile.mkdtemp(prefix="lint_", dir=tmp))
    files = []
    for f in cfg["lint"]:
        if f == cfg["file"]:
            p = d / Path(f).name
            p.write_text(mutated)
            files.append(str(p))
        else:
            files.append(str(ROOT / f))
    r = subprocess.run(["verilator", "--lint-only", "-Wno-fatal", "-Wno-lint", "-Wno-style", "--top-module",
                        cfg["top"], *files], capture_output=True, text=True, cwd=ROOT)
    shutil.rmtree(d, ignore_errors=True)
    return r.returncode == 0


def cmd_plan(a) -> int:
    mods = ([m for t in a.modules.split(",") for m in (config.WEEKLY if t == "weekly" else [t])] if a.modules
            else config.ENABLED)
    tmp = Path(tempfile.mkdtemp(prefix="mutgen_plan_"))
    plan = {"seed": a.seed, "modules": {}, "mutants": []}
    for m in mods:
        cfg = config.MODULES[m]
        src = (ROOT / cfg["file"]).read_text()
        sites = find_sites(src)
        seen, uniq = set(), []
        for s in sites:
            text = apply_site(src, s)
            h = hashlib.sha1(text.encode()).hexdigest()
            if h in seen or text == src:
                continue
            seen.add(h)
            uniq.append((s, text))
        raw, n_unique = len(sites), len(uniq)
        rng = random.Random(f"{a.seed}:{m}")
        cap = cfg.get("cap")   # None = exhaustive (no sampling); a set cap is reported as "sampled" in the table
        if cap and len(uniq) > cap:
            uniq = rng.sample(uniq, cap)
        with ThreadPoolExecutor(max_workers=a.jobs) as ex:
            ok = list(ex.map(lambda st: lint_ok(m, st[1], tmp), uniq))
        ids, valid = Counter(), 0
        for (s, _), good in zip(uniq, ok):
            if not good:
                continue
            valid += 1
            mid = site_id(m, src, s)
            ids[mid] += 1
            if ids[mid] > 1:
                mid += f"-{ids[mid]}"
            plan["mutants"].append(dict(id=mid, module=m, file=cfg["file"], op=s.op, line=s.line,
                                        start=s.start, end=s.end, repl=s.repl, orig=s.orig,
                                        src_sha=hashlib.sha1(src.encode()).hexdigest()))
        by_op = Counter(x["op"] for x in plan["mutants"] if x["module"] == m)
        plan["modules"][m] = dict(sites=raw, unique=n_unique, sampled=len(uniq), invalid=len(uniq) - valid,
                                  valid=valid, by_op=dict(by_op))
        print(f"{m}: sites={raw} unique={n_unique} sampled={len(uniq)} invalid={len(uniq)-valid} valid={valid}",
              flush=True)
    shutil.rmtree(tmp, ignore_errors=True)
    Path(a.out).write_text(json.dumps(plan, indent=1))
    print(f"total valid mutants: {len(plan['mutants'])}")
    return 0


# ----------------------------------------------------------------------------------------------- run
def sh(cmd, timeout, env=None, cwd=None) -> subprocess.CompletedProcess:
    e = dict(os.environ)
    e.update(env or {})
    try:
        return subprocess.run(cmd, cwd=cwd or ROOT, env=e, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as ex:
        out = ex.stdout.decode() if isinstance(ex.stdout, bytes) else (ex.stdout or "")
        return subprocess.CompletedProcess(cmd, 124, out + "\n[timeout]", "")


def pytest_failed(r) -> bool:
    """A test failed or errored (not just a nonzero exit: the lockstep conftest exits 1 on coverage gaps alone)."""
    return bool(re.search(r"\b\d+ (failed|error)", r.stdout)) or "Interrupted" in r.stdout


def run_stage(name: str, tmp: Path, mod: str | None = None) -> tuple[str, str]:
    """-> (verdict, detail) with verdict in killed | survived | invalid | timeout | inconclusive."""
    st = config.STAGES[name]
    k = st["kind"]
    if k == "latch":
        # a dropped combinational default infers a latch: real hardware fault, killed by lint (the mutated file is in place)
        r = sh(["verilator", "--lint-only", "-Wall", "-Wno-fatal", "--top-module", config.MODULES[mod]["top"],
                *config.MODULES[mod]["lint"]], 300)
        if r.returncode == 124:
            return "inconclusive", "latch lint timeout"
        return ("killed", "latch") if re.search(r"%Warning-(LATCH|SELRANGE)", r.stdout + r.stderr) else ("survived", "")
    if k == "pytest":
        b = sh(st["build"], 1800)
        if b.returncode:
            return "invalid", "build failed: " + (b.stdout + b.stderr)[-300:]
        r = sh([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", *st.get("args", []), *st["tests"]],
               st["timeout"], {"HYPOTHESIS_PROFILE": "ci"})
        # guard: a stage that deliberately lacks a build (the depth-2-only chip stage has no build4) must never count
        # a missing-build failure as a kill; such a run is inconclusive and the mutant goes on to the full stage
        if st.get("guard") and st["guard"] in r.stdout + r.stderr:
            return "inconclusive", f"guard '{st['guard']}' hit"
        if r.returncode == 124:
            return "timeout", "pytest timeout"
        if pytest_failed(r):
            m = re.search(r"^FAILED \S+::(\w+)", r.stdout, re.M) or re.search(r"^ERROR \S+::(\w+)", r.stdout, re.M)
            return "killed", m.group(1) if m else "pytest"
        if re.search(r"\b\d+ passed", r.stdout):
            return "survived", ""
        return "inconclusive", "pytest: " + r.stdout[-200:]
    if k == "unit":
        out = tmp / st["tb"]
        shutil.rmtree(out, ignore_errors=True)
        b = sh(["verilator", "--binary", "--timing", "-Wno-fatal", "-Wno-lint", "-Wno-style", "--top-module",
                st["tb"], "--Mdir", str(out), "-j", "2", *st.get("rtl", [f"rtl/{st['dut']}.sv"]),
                f"{st.get('dir', 'test/unit')}/{st['tb']}.sv"], 600)
        if b.returncode:
            return "invalid", "unit build failed: " + (b.stdout + b.stderr)[-300:]
        r = sh([str(out / f"V{st['tb']}")], st["timeout"])
        if r.returncode == 124:
            return "timeout", "unit timeout"
        if r.returncode != 0 or "PASS" not in r.stdout:
            return "killed", st["tb"]
        return "survived", ""
    if k == "sby":
        wd = tmp / ("sby_" + name)
        shutil.rmtree(wd, ignore_errors=True)
        r = sh(["sby", "-f", "-d", str(wd), st["sby"], *([st["task"]] if st["task"] else [])], st["timeout"], cwd=ROOT / "formal")
        out = r.stdout + r.stderr
        if r.returncode == 124:
            return "inconclusive", f"{name} timeout"
        if re.search(r"DONE \(FAIL", out):
            return "killed", name
        if re.search(r"DONE \(PASS", out):
            return "survived", ""
        if re.search(r"ERROR", out):
            return "invalid", f"{name} tool error: " + out[-200:]
        return "inconclusive", f"{name} rc={r.returncode}"
    raise ValueError(k)


_BASE_WHY: dict = {}
_STAGE_OK: dict[str, bool] = {}


def run_stages(stages: list[str], tmp: Path, mod: str | None = None) -> tuple[str, str, str]:
    """-> (verdict, stage, detail). Stops at the first kill/invalid. Inconclusive and timeout-free survivors go on."""
    note = ""
    for s in stages:
        v, d = run_stage(s, tmp, mod)
        if v in ("killed", "invalid"):
            return v, s, d
        if v == "timeout":
            return "killed", s, "timeout (hang)"
        if v == "inconclusive":
            note = (note + "; " if note else "") + d
    return ("survived" if not note else "survived"), stages[-1], note


def cmd_run(a) -> int:
    plan = json.loads(Path(a.plan).read_text())
    mut = plan["mutants"]
    rng = random.Random(f"{plan['seed']}:shuffle")
    order = sorted(mut, key=lambda m: m["id"])
    rng.shuffle(order)
    mine = [m for i, m in enumerate(order) if i % a.shards == a.shard]
    if a.modules:
        keep = set(a.modules.split(","))
        mine = [m for m in mine if m["module"] in keep]
    if a.limit:
        mine = mine[:a.limit]
    tmp = Path(tempfile.mkdtemp(prefix="mutgen_run_"))
    out = open(a.out, "w")
    mods = sorted({m["module"] for m in mine})
    # baseline: each stage must pass on the clean tree. A stage that does not is dropped for this run (and reported):
    # every kill it made would be meaningless. A module with no working stage gets status no_oracle.
    stages_ok: dict[str, list[str]] = {}
    for mod in mods:
        good = []
        for st in config.MODULES[mod]["stages"]:
            key = (st, mod) if config.STAGES[st]["kind"] == "latch" else st
            if key in _STAGE_OK:
                ok = _STAGE_OK[key]
            else:
                v, _, d = run_stages([st], tmp, mod)
                ok = v == "survived" and not d
                _STAGE_OK[key] = ok
                if not ok:
                    print(f"  baseline detail: verdict={v} {d!r}"[:600], flush=True)
                    _BASE_WHY[key] = f"{v}: {d}"[:300]
            print(f"baseline {mod} stage {st}: {'ok' if ok else 'FAILED on the clean tree, dropped'}", flush=True)
            out.write(json.dumps(dict(id=f"baseline:{mod}:{st}", status="baseline_ok" if ok else "baseline_fail",
                                      module=mod, stage=st,
                                      **({} if ok else {"why": _BASE_WHY.get(key, "")}))) + "\n")
            if ok:
                good.append(st)
        stages_ok[mod] = good
    for i, m in enumerate(mine):
        path = ROOT / m["file"]
        orig = path.read_text()
        if hashlib.sha1(orig.encode()).hexdigest() != m["src_sha"]:
            print(f"stale plan for {m['file']}", file=sys.stderr)
            return 2
        t0 = time.time()
        if not stages_ok[m["module"]]:
            out.write(json.dumps(dict(id=m["id"], module=m["module"], op=m["op"], line=m["line"],
                                      status="no_oracle", stage="", detail="no stage passes on the clean tree",
                                      secs=0)) + "\n")
            continue
        try:
            path.write_text(orig[:m["start"]] + m["repl"] + orig[m["end"]:])
            v, s, d = run_stages(stages_ok[m["module"]], tmp, m["module"])
        finally:
            path.write_text(orig)
        rec = dict(id=m["id"], module=m["module"], op=m["op"], line=m["line"], status=v, stage=s, detail=d,
                   secs=round(time.time() - t0, 1))
        out.write(json.dumps(rec) + "\n")
        out.flush()
        print(f"[{i+1}/{len(mine)}] {m['id']} {v} {s} {rec['secs']}s {d[:60]}", flush=True)
    # leave the build dirs consistent with the clean tree
    out.close()
    shutil.rmtree(tmp, ignore_errors=True)
    return 0


# --------------------------------------------------------------------------------------------- report
def cmd_report(a) -> int:
    plan = json.loads(Path(a.plan).read_text())
    byid = {m["id"]: m for m in plan["mutants"]}
    recs = []
    for f in sorted(Path(a.results).rglob("*.jsonl")):
        for line in f.read_text().splitlines():
            if line.strip():
                recs.append(json.loads(line))
    base_fail = sorted({(r["module"], r["stage"]) for r in recs if r["status"] == "baseline_fail"})
    recs = [r for r in recs if not r["status"].startswith("baseline")]
    cls = {}
    cp = HERE / "classified.json"
    if cp.exists():
        cls = {c["id"]: c for c in json.loads(cp.read_text())}
    missing = [i for i in byid if i not in {r["id"] for r in recs}]
    per = defaultdict(Counter)
    for r in recs:
        per[r["module"]][r["status"]] += 1
    L = ["# Mutation campaign results", ""]
    if base_fail:
        L += ["Stages dropped because they fail on the clean tree (their kills would be meaningless): " +
              ", ".join(f"{m}/{s}" for m, s in base_fail), ""]
    L += ["| module | sites | unique | coverage | invalid (lint) | valid (with oracle) | killed | timeout-kill | survived | equivalent (unconditional) | "
          "equivalent (enforced contract) | equivalent (contract pending) | classified gap | unclassified | raw kill rate | adjusted kill rate |", "|" + "---|" * 16]
    tot = Counter()
    un_by_mod: dict[str, int] = {}
    for m, info in plan["modules"].items():
        c = per[m]
        surv = [r for r in recs if r["module"] == m and r["status"] == "survived"]
        def n_cls(k, st=None):
            return sum(1 for r in surv if cls.get(r["id"], {}).get("class") == k and (st is None or cls[r["id"]].get("contract_status") == st))
        eq_u, eq_c, eq_p = n_cls("equivalent"), n_cls("equivalent_under_contract", "enforced"), n_cls("equivalent_under_contract", "pending")
        eq = eq_u + eq_c + eq_p
        gap = sum(1 for r in surv if cls.get(r["id"], {}).get("class") == "gap")
        un = len(surv) - eq - gap
        un_by_mod[m] = un
        tk = sum(1 for r in recs if r["module"] == m and r["status"] == "killed" and "timeout" in r.get("detail", ""))
        inv = c["invalid"]
        noo = c["no_oracle"]
        valid = info["valid"] - inv - noo
        rate = (c["killed"] / valid * 100) if valid else 0
        adj_m = (c["killed"] / (valid - eq) * 100) if valid - eq else 0
        cov = "exhaustive" if info["sampled"] >= info["unique"] else f"SAMPLED {info['sampled']}/{info['unique']}"
        L.append(f"| {m} | {info['sites']} | {info['unique']} | {cov} | {info['invalid'] + inv} | {valid} | {c['killed']} | "
                 f"{tk} | {c['survived']} | {eq_u} | {eq_c} | {eq_p} | {gap} | {un} | {rate:.1f}%{' (no oracle: %d)' % noo if noo else ''} | {adj_m:.1f}% |")
        for k, v in (("sites", info["sites"]), ("unique", info["unique"]), ("invalid", info["invalid"] + inv),
                     ("valid", valid), ("killed", c["killed"]), ("tk", tk), ("survived", c["survived"]),
                     ("eq", eq), ("eq_u", eq_u), ("eq_c", eq_c), ("eq_p", eq_p), ("gap", gap), ("un", un)):
            tot[k] += v
    rate = tot["killed"] / tot["valid"] * 100 if tot["valid"] else 0
    adj = tot["killed"] / (tot["valid"] - tot["eq"]) * 100 if tot["valid"] - tot["eq"] else 0
    L += [f"| **total** | {tot['sites']} | {tot['unique']} | | {tot['invalid']} | {tot['valid']} | {tot['killed']} | "
          f"{tot['tk']} | {tot['survived']} | {tot['eq_u']} | {tot['eq_c']} | {tot['eq_p']} | {tot['gap']} | {tot['un']} | **{rate:.1f}%** | **{adj:.1f}%** |", ""]
    L += [f"Raw kill rate {rate:.1f}% ({tot['killed']}/{tot['valid']}); excluding all classified equivalents {adj:.1f}% (equivalents stay in the raw denominator). Contract-pending equivalents: {tot['eq_p']}. "
          f"Mutants not run (shard died or timed out): {len(missing)}.", ""]
    L += ["## Kill rate by operator", "", "| operator | killed | survived |", "|---|---|---|"]
    byop = defaultdict(Counter)
    for r in recs:
        byop[r["op"]][r["status"]] += 1
    for op in OPS:
        if op in byop:
            L.append(f"| {op} | {byop[op]['killed']} | {byop[op]['survived']} |")
    L += ["", "## Survivors", "", "| id | line | op | class | note |", "|---|---|---|---|---|"]
    for r in sorted((r for r in recs if r["status"] == "survived"), key=lambda r: (r["module"], r["line"])):
        c = cls.get(r["id"], {})
        L.append(f"| `{r['id']}` | {r['module']}:{r['line']} | {r['op']} | {c.get('class', 'UNCLASSIFIED')} | "
                 f"{c.get('reason', r.get('detail', ''))[:120]} |")
    L += ["", "## Survivor detail", ""]
    for r in sorted((r for r in recs if r["status"] == "survived"), key=lambda r: (r["module"], r["line"])):
        m = byid[r["id"]]
        L += [f"- `{r['id']}` {m['file']}:{m['line']} {m['op']}: `{m['orig'].strip()[:100]}` -> `{m['repl'].strip()[:100]}`"]
    Path(a.out_md).write_text("\n".join(L) + "\n")
    Path(a.out_md).with_suffix(".json").write_text(json.dumps(dict(total=dict(tot), per_module={k: dict(v) for k, v in per.items()}, missing=len(missing)), indent=1))
    print("\n".join(L[:30]))
    # Gate: every survivor must be a proven equivalent (classified.json) in every gated module; a survivor that is
    # unclassified, a classified "gap", or a mutant that was not run fails the campaign. Raw and equivalent-adjusted
    # rates are both printed above; the adjusted rate over the gated modules must be 100%.
    skip = set(filter(None, (a.gate_skip or "").split(",")))
    bad = {m: n for m, n in un_by_mod.items() if n and m not in skip}
    gaps = sum(1 for r in recs if r["status"] == "survived" and cls.get(r["id"], {}).get("class") == "gap" and r["module"] not in skip)
    dropped = [(m, s) for m, s in base_fail if m not in skip]
    if a.gate and dropped:   # survivors of a module that lost an oracle say nothing about the tests
        print("MUTATION GATE FAILED: stages fail on the clean tree: " + ", ".join(f"{m}/{s}" for m, s in dropped), file=sys.stderr)
        return 1
    if a.gate and (bad or gaps):
        print(f"MUTATION GATE FAILED: unclassified survivors {bad}, classified gaps {gaps}", file=sys.stderr)
        return 1
    return 1 if missing else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--out", default="plan.json")
    p.add_argument("--modules")
    p.add_argument("--seed", type=int, default=config.SEED)
    p.add_argument("--jobs", type=int, default=os.cpu_count() or 2)
    r = sub.add_parser("run")
    r.add_argument("--plan", required=True)
    r.add_argument("--shard", type=int, default=0)
    r.add_argument("--shards", type=int, default=1)
    r.add_argument("--out", required=True)
    r.add_argument("--modules")
    r.add_argument("--limit", type=int, default=0)
    q = sub.add_parser("report")
    q.add_argument("--plan", required=True)
    q.add_argument("--results", required=True)
    q.add_argument("--out-md", required=True)
    q.add_argument("--gate", action="store_true", help="exit 1 on any unclassified survivor (see cmd_report)")
    q.add_argument("--gate-skip", default="", help="comma list of modules not gated yet")
    a = ap.parse_args()
    return {"plan": cmd_plan, "run": cmd_run, "report": cmd_report}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
