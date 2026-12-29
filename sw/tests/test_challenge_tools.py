"""Unit tests for scripts/challenge/ (the outsider held-out challenge kit)."""
import hashlib
import json
import struct
import subprocess
import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[2] / "scripts" / "challenge"
sys.path.insert(0, str(TOOLS))

import commit_pick      # noqa: E402
import seal_gds         # noqa: E402
import verify_pick      # noqa: E402

NONCE = "00112233445566778899aabbccddeeff"


# -- commit / reveal -----------------------------------------------------------
def test_commit_known_vector():
    want = hashlib.sha256(b"lyrebird-pick-v1|" + NONCE.encode() + b"|Sony SIRC IR").hexdigest()
    assert commit_pick.commitment("Sony SIRC IR", NONCE) == want
    assert len(want) == 64


def test_reveal_roundtrip_and_failures():
    c = commit_pick.commitment("Sony SIRC IR", NONCE)
    assert verify_pick.verify(c, "Sony SIRC IR", NONCE)
    assert verify_pick.verify(c.upper(), "Sony SIRC IR", NONCE.upper())
    assert not verify_pick.verify(c, "Sony SIRC IR ", NONCE)           # one space more
    assert not verify_pick.verify(c, "sony sirc ir", NONCE)             # case matters
    assert not verify_pick.verify(c, "Sony SIRC IR", "ff" * 16)         # wrong nonce


def test_commit_rejects_non_hex_nonce():
    with pytest.raises(ValueError):
        commit_pick.commitment("x", "not-hex")


def test_nonce_stops_dictionary_guessing():
    # same pick, different nonces give different commits; no nonce-free hash matches
    a = commit_pick.commitment("DShot", "aa" * 16)
    b = commit_pick.commitment("DShot", "bb" * 16)
    assert a != b
    assert a != hashlib.sha256(b"DShot").hexdigest()


def test_cli_commit_then_verify(tmp_path):
    rev = tmp_path / "reveal.json"
    out = subprocess.run([sys.executable, str(TOOLS / "commit_pick.py"), "--pick", "Sony SIRC IR",
                          "--reveal-out", str(rev)], capture_output=True, text=True, check=True)
    commit = out.stdout.strip()
    assert len(commit) == 64
    ok = subprocess.run([sys.executable, str(TOOLS / "verify_pick.py"), "--commit", commit,
                         "--reveal", str(rev)], capture_output=True, text=True)
    assert ok.returncode == 0 and "MATCHES" in ok.stdout
    bad = subprocess.run([sys.executable, str(TOOLS / "verify_pick.py"), "--commit", "0" * 64,
                          "--reveal", str(rev)], capture_output=True, text=True)
    assert bad.returncode == 1


# -- seal ------------------------------------------------------------------------
def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture()
def repo(tmp_path):
    r = tmp_path / "repo"
    (r / "rtl").mkdir(parents=True)
    (r / "src").mkdir()
    (r / "sw").mkdir()
    (r / "rtl" / "engine.sv").write_text("module engine; endmodule\n")
    (r / "src" / "config.json").write_text("{}\n")
    (r / "info.yaml").write_text("project: {title: t}\n")
    (r / "sw" / "a.pasm").write_text("nop\n")
    git(r, "init", "-q", "-b", "main")
    git(r, "config", "user.email", "t@example.com")
    git(r, "config", "user.name", "t")
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "freeze")
    git(r, "tag", "rtl-freeze")
    return r


def tiny_gds(year=2026, layer=1):
    """HEADER, BGNLIB with two dates, one LAYER record, ENDLIB."""
    return (struct.pack(">HBBh", 6, 0, 2, 600) + struct.pack(">HBB12h", 28, 1, 2, *[year, 12, 29, 1, 2, 3] * 2)
            + struct.pack(">HBBh", 6, 13, 2, layer) + struct.pack(">HBB", 4, 4, 0))


def test_seal_and_verify(repo, tmp_path):
    gds = tmp_path / "design.gds"
    gds.write_bytes(tiny_gds())
    m = seal_gds.make_manifest(gds, repo / "info.yaml", "rtl-freeze", repo=repo)
    assert m["files"]["gds"]["sha256"] == hashlib.sha256(gds.read_bytes()).hexdigest()
    assert m["git_commit"] == git(repo, "rev-parse", "HEAD")
    assert m["git_trees"]["rtl"] == git(repo, "rev-parse", "HEAD:rtl")
    assert seal_gds.verify_manifest(m, gds, repo / "info.yaml") == []
    gds.write_bytes(tiny_gds(year=2027))                              # only the date stamps differ
    assert seal_gds.verify_manifest(m, gds, repo / "info.yaml") == []
    gds.write_bytes(tiny_gds() + b"x")                                # data after the end of the library
    with pytest.raises(SystemExit):
        seal_gds.verify_manifest(m, gds, repo / "info.yaml")
    gds.write_bytes(tiny_gds(layer=2))                                # one shape on another layer
    problems = seal_gds.verify_manifest(m, gds, repo / "info.yaml")
    assert len(problems) == 1 and "gds" in problems[0]
    (repo / "info.yaml").write_text("project: {title: other}\n")
    assert len(seal_gds.verify_manifest(m, gds, repo / "info.yaml")) == 2


def test_seal_refuses_wrong_state(repo, tmp_path):
    gds = tmp_path / "design.gds"
    gds.write_bytes(tiny_gds())
    m = seal_gds.make_manifest(gds, repo / "info.yaml", "rtl-freeze", repo=repo)
    assert len(seal_gds.verify_manifest({**m, "schema": "lyrebird-seal-v1"}, gds, repo / "info.yaml")) == 1
    gds.write_bytes(tiny_gds()[:-4])                                  # cut off before ENDLIB
    with pytest.raises(SystemExit):
        seal_gds.verify_manifest(m, gds, repo / "info.yaml")
    gds.write_bytes(tiny_gds())
    (repo / "rtl" / "engine.sv").write_text("module other; endmodule\n")
    with pytest.raises(SystemExit, match="not committed"):
        seal_gds.make_manifest(gds, repo / "info.yaml", "rtl-freeze", repo=repo)
    git(repo, "commit", "-q", "-a", "-m", "later")
    with pytest.raises(SystemExit, match="not the commit"):
        seal_gds.make_manifest(gds, repo / "info.yaml", "rtl-freeze", repo=repo)


def test_seal_cli_roundtrip(repo, tmp_path):
    gds = tmp_path / "d.gds"
    gds.write_bytes(tiny_gds())
    out = tmp_path / "seal.json"
    subprocess.run([sys.executable, str(TOOLS / "seal_gds.py"), "seal", "--gds", str(gds), "--info",
                    str(repo / "info.yaml"), "--tag", "rtl-freeze", "--out", str(out)],
                   cwd=repo, check=True, capture_output=True)
    assert json.loads(out.read_text())["git_tag"] == "rtl-freeze"
    ok = subprocess.run([sys.executable, str(TOOLS / "seal_gds.py"), "verify", str(out), "--gds", str(gds),
                         "--info", str(repo / "info.yaml")], capture_output=True, text=True)
    assert ok.returncode == 0 and "seal OK" in ok.stdout


# -- no RTL change ---------------------------------------------------------------
def verify_script(repo, *args):
    return subprocess.run(["bash", str(TOOLS / "verify_no_rtl_change.sh"), *args], cwd=repo,
                          capture_output=True, text=True)


def commit(repo, msg):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", msg)


def test_firmware_only_solution_passes(repo):
    (repo / "sw" / "b.pasm").write_text("nop\nnop\n")
    commit(repo, "firmware")
    (repo / "sw" / "test_b.py").write_text("def test(): pass\n")
    commit(repo, "test")
    r = verify_script(repo, "rtl-freeze", "HEAD")
    assert r.returncode == 0, r.stderr
    assert "byte-identical" in r.stdout and "sw/b.pasm" in r.stdout


@pytest.mark.parametrize("path,content", [("rtl/engine.sv", "module engine; wire x; endmodule\n"),
                                          ("src/config.json", '{"a": 1}\n'),
                                          ("info.yaml", "project: {title: changed}\n"),
                                          ("rtl/new.sv", "module n; endmodule\n")])
def test_design_change_fails(repo, path, content):
    (repo / path).write_text(content)
    commit(repo, "sneaky")
    r = verify_script(repo, "rtl-freeze", "HEAD")
    assert r.returncode == 1
    assert "CHANGED" in r.stderr


def test_change_then_revert_is_still_caught(repo):
    """A solution that edits rtl/ in one commit and puts it back in the next must fail:
    the check looks at every commit, not only the last."""
    old = (repo / "rtl" / "engine.sv").read_text()
    (repo / "rtl" / "engine.sv").write_text("module engine; wire y; endmodule\n")
    commit(repo, "edit")
    (repo / "rtl" / "engine.sv").write_text(old)
    commit(repo, "revert")
    assert git(repo, "diff", "rtl-freeze", "HEAD", "--", "rtl") == ""     # plain diff is clean
    r = verify_script(repo, "rtl-freeze", "HEAD")
    assert r.returncode == 1 and "differs at commit" in r.stderr


def test_bad_refs_and_non_descendant(repo):
    assert verify_script(repo, "no-such-tag", "HEAD").returncode == 2
    git(repo, "checkout", "-q", "-b", "other", "rtl-freeze")
    (repo / "sw" / "c.pasm").write_text("nop\n")
    commit(repo, "c")
    git(repo, "checkout", "-q", "main")
    (repo / "sw" / "d.pasm").write_text("nop\n")
    commit(repo, "d")
    assert verify_script(repo, "other", "main").returncode == 2        # main is not a descendant of other
