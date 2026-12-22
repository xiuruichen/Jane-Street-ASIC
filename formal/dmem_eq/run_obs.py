#!/usr/bin/env python3
"""Prove the mutants in obs_mutants.json observationally equivalent to dmem_rings (f_obs_dmem.sv, abc pdr, unbounded).

"survivors" must all prove; "controls" (mutants the lockstep tests kill) must all fail, which shows the miter can see
a real fault. Needs `. scripts/env.sh`. Options: --jobs N, --only TEXT (substring of the mutant id),
--shard I/N (every N-th mutant, I from 1).
"""
import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
RTL = HERE.parents[1] / "rtl"
SBY = """[options]
mode prove

[engines]
abc pdr

[script]
plugin -i slang
read_slang --top f_obs_dmem isa_pkg.sv dmem_rings.sv dmem_rings_m.sv f_obs_dmem.sv
prep -top f_obs_dmem
memory_map
setundef -zero -init
techmap
setundef -zero

[files]
isa_pkg.sv
dmem_rings.sv
dmem_rings_m.sv
f_obs_dmem.sv
"""


def prove(m: dict) -> str:
    src = (RTL / "dmem_rings.sv").read_text()
    if hashlib.sha1(src.encode()).hexdigest() != m["src_sha"]:
        raise SystemExit("dmem_rings.sv changed: regenerate obs_mutants.json from a new mutation plan")
    d = HERE / "work" / ("obs_" + m["id"].split(":")[-1])
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    text = src[:m["start"]] + m["repl"] + src[m["end"]:]
    (d / "dmem_rings_m.sv").write_text(text.replace("module dmem_rings ", "module dmem_rings_m ", 1))
    for f in (RTL / "isa_pkg.sv", RTL / "dmem_rings.sv", HERE / "f_obs_dmem.sv"):
        shutil.copy(f, d)
    (d / "eq.sby").write_text(SBY)
    r = subprocess.run(["sby", "-f", "-d", "run", "eq.sby"], cwd=d, capture_output=True, text=True)
    status = d / "run" / "status"
    word = status.read_text().split()[0] if status.exists() else "ERROR"
    return word if word in ("PASS", "FAIL") else f"{word} rc={r.returncode} {r.stdout[-400:]}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--only", default="")
    ap.add_argument("--shard", default="1/1")
    a = ap.parse_args()
    si, sn = map(int, a.shard.split("/"))
    data = json.loads((HERE / "obs_mutants.json").read_text())
    work = [(m, w) for k, w in (("controls", "FAIL"), ("survivors", "PASS")) for m in data[k] if a.only in m["id"]]
    work = work[si - 1::sn]
    bad = 0
    with ThreadPoolExecutor(a.jobs) as ex:
        for (m, want), got in zip(work, ex.map(prove, [m for m, _ in work])):
            bad += got != want
            print(f"{m['id']} line {m['line']}: {got} (want {want}){'' if got == want else '  <-- WRONG'}", flush=True)
    print(f"{len(work) - bad} of {len(work)} as expected")
    return int(bad > 0 or not work)


if __name__ == "__main__":
    sys.exit(main())
