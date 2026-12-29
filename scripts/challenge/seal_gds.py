#!/usr/bin/env python3
"""Seal the submitted design: hash the GDS and info.yaml and write a manifest.

    python scripts/challenge/seal_gds.py seal --gds tt_um_lyrebird.gds --info info.yaml \
        --tag rtl-freeze --out seal.json
    python scripts/challenge/seal_gds.py verify seal.json --gds tt_um_lyrebird.gds --info info.yaml

The manifest records SHA-256 of both files, a hash of the GDS content without its date
stamps (a rebuild of the same design changes only those), the git commit and tag, and the git tree
hashes of rtl/ and src/ at that commit, so `verify_no_rtl_change.sh` can later prove
that the solution commits changed neither. Publish the manifest (and its SHA-256) in a
public GitHub release; GitHub's release timestamp is the public timestamp. An optional
OpenTimestamps proof can be made with `ots stamp seal.json`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gds_same import content_hash  # noqa: E402

SCHEMA = "lyrebird-seal-v2"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def git(*args: str, cwd: Path | None = None) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


def make_manifest(gds: Path, info: Path, tag: str | None, repo: Path = Path("."),
                  now: datetime | None = None) -> dict:
    commit = git("rev-parse", "HEAD", cwd=repo)
    if git("status", "--porcelain", "--", "rtl", "src", "info.yaml", cwd=repo):
        raise SystemExit("rtl/, src/ or info.yaml has changes that are not committed")
    if tag and git("rev-parse", f"{tag}^{{commit}}", cwd=repo) != commit:
        raise SystemExit(f"tag {tag} is not the commit that is checked out")
    trees = {p: git("rev-parse", f"HEAD:{p}", cwd=repo) for p in ("rtl", "src")}
    return {
        "schema": SCHEMA,
        "created_utc": (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "git_commit": commit,
        "git_tag": tag,
        "git_trees": trees,
        "files": {
            "gds": {"name": gds.name, "sha256": sha256_file(gds),
                    "content_sha256": content_hash(str(gds))[0], "bytes": gds.stat().st_size},
            "info_yaml": {"name": info.name, "sha256": sha256_file(info), "bytes": info.stat().st_size},
        },
    }


def verify_manifest(manifest: dict, gds: Path, info: Path) -> list[str]:
    """-> list of problems (empty means the files match the seal).

    It compares files only. verify_no_rtl_change.sh compares the commits."""
    problems = []
    if manifest.get("schema") != SCHEMA:
        return [f"this version reads {SCHEMA}, the seal is {manifest.get('schema')!r}"]
    for key, field, got in (("gds", "content_sha256", content_hash(str(gds))[0]),
                            ("info_yaml", "sha256", sha256_file(info))):
        want = manifest["files"][key][field]
        if want != got:
            problems.append(f"{key}: {field} {got} != sealed {want}")
    return problems


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("seal")
    s.add_argument("--gds", type=Path, required=True)
    s.add_argument("--info", type=Path, default=Path("info.yaml"))
    s.add_argument("--tag")
    s.add_argument("--out", type=Path, default=Path("seal.json"))
    v = sub.add_parser("verify")
    v.add_argument("manifest", type=Path)
    v.add_argument("--gds", type=Path, required=True)
    v.add_argument("--info", type=Path, default=Path("info.yaml"))
    a = ap.parse_args(argv)
    if a.cmd == "seal":
        m = make_manifest(a.gds, a.info, a.tag)
        text = json.dumps(m, indent=2, sort_keys=True) + "\n"
        a.out.write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {a.out}")
        print(f"gds sha256       {m['files']['gds']['sha256']}")
        print(f"manifest sha256  {hashlib.sha256(text.encode()).hexdigest()}")
        return 0
    problems = verify_manifest(json.loads(a.manifest.read_text(encoding="utf-8")), a.gds, a.info)
    for p in problems:
        print("MISMATCH:", p, file=sys.stderr)
    if not problems and sha256_file(a.gds) != json.loads(a.manifest.read_text(encoding="utf-8"))["files"]["gds"]["sha256"]:
        print("note: same layout, different date stamps (a rebuild of the sealed design)")
    print("seal OK" if not problems else "seal BROKEN")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
