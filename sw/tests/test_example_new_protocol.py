"""examples/new-protocol does what its README says: each suggested edit works, and an edit on one side only is noticed.

With LYREBIRD_BLIND_SIM (a replay program built by scripts/challenge/blind/build_replay.sh) the same pins also run on
the RTL.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "examples" / "new-protocol"

SYNC = [("example.pasm", "SYNC 0x2DD4", "SYNC 0x1ACF"), ("run.py", "SYNC = 0x2DD4", "SYNC = 0x1ACF")]
RATE = [("example.pasm", "BAUD 2000000", "BAUD 5000000"), ("run.py", "60_000_000 / 2_000_000", "60_000_000 / 5_000_000")]
POLARITY = [("example.pasm", "mode=manch idle en", "mode=manch_inv idle en"),
            ("run.py", "ONE_IS = (0, 1)", "ONE_IS = (1, 0)")]
CRC = [("run.py", "CRC_POLY, CRC_INIT = 0x2F, 0xFF", "CRC_POLY, CRC_INIT = 0x31, 0x00")]
NO_CRC = [("example.pasm", "crc enable ", "crc disable")]


def run(tmp_path, edits, *args):
    for name in ("example.pasm", "run.py"):
        text = (EXAMPLE / name).read_text(encoding="utf-8")
        if name == "run.py":
            text = text.replace("ROOT = HERE.parents[1]", f"ROOT = Path({str(ROOT)!r})")
        for file, old, new in edits:
            if file == name:
                assert text.count(old) == 1, old
                text = text.replace(old, new)
        (tmp_path / name).write_text(text, encoding="utf-8")
    sim = os.environ.get("LYREBIRD_BLIND_SIM")
    args = [*args, "--sim", sim] if sim else list(args)
    return subprocess.run([sys.executable, "run.py", *args], cwd=tmp_path, capture_output=True, text=True)


@pytest.mark.parametrize("edits", [[], SYNC, RATE, POLARITY, CRC, SYNC + RATE + POLARITY + CRC],
                         ids=["as-is", "sync", "rate", "polarity", "crc", "all"])
def test_edit_on_both_sides_passes(tmp_path, edits):
    p = run(tmp_path, edits)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "PASS on the model" in p.stdout
    assert ("PASS on the RTL" in p.stdout) == bool(os.environ.get("LYREBIRD_BLIND_SIM"))
    assert (tmp_path / "new-protocol.vcd").exists()


@pytest.mark.parametrize("edits", [SYNC[:1], RATE[:1], POLARITY[:1], NO_CRC], ids=["sync", "rate", "polarity", "no-crc"])
def test_edit_on_one_side_fails(tmp_path, edits):
    p = run(tmp_path, edits)
    assert p.returncode != 0 and "FAIL" in p.stderr, p.stdout + p.stderr


def test_longest_frame(tmp_path):
    p = run(tmp_path, [], "--data", "x" * 200)
    assert p.returncode == 0, p.stdout + p.stderr
