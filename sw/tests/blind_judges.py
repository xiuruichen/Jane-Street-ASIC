"""Runs the published blind-round judges on the firmware of sw/firmware.

The judge (docs/process/blind-round/tests/<protocol>/judge.py, or tests-corrected) and the adapter
(docs/process/blind-round/submissions/<protocol>/try1/adapter.py) are the published files, loaded in place and
never changed. The adapter assembles its programs by the names it was published with, so the test copies the
library file under that name into a temporary directory. The run is the one of scripts/challenge/blind/blind_run.py,
with the same seed, so the clock count equals the Clocks column of docs/process/blind-round/results.md.

The RTL replay needs a binary: --gl-sim or LYREBIRD_BLIND_SIM. Without one the test is skipped.
"""
import hashlib
import importlib.util
import os
import random
import shutil
import sys
import tempfile
import traceback
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ROUND = ROOT / "docs" / "process" / "blind-round"
FIRMWARE = ROOT / "sw" / "firmware"
RANDOMNESS = "368ffe4a73f95178b6adeb7b95bd92ec379dd65f85c1b5819064219bc4ebf7bc"   # scripts/challenge/blind/score.sh

for _p in (ROOT / "scripts" / "challenge" / "blind", ROOT / "test" / "gl"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from lyrebird.trace import have_sigrok  # noqa: E402

needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")


def sim_path(config):
    try:                                    # the option exists only when the gl_shadow plugin is loaded
        sim = config.getoption("--gl-sim")
    except ValueError:
        sim = None
    return sim or os.environ.get("LYREBIRD_BLIND_SIM")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _replay(sim, pins, seed):
    import subprocess
    p = subprocess.run([sim, str(seed)], input=bytes(pins), capture_output=True)
    return p.returncode, p.stdout.decode(errors="replace").strip()


def check_blind(request, tmp_path, protocol, files, clocks, corrected=False):
    """Judge ``protocol`` on the library programs ``files`` ({published name: sw/firmware name})."""
    sim = sim_path(request.config)
    if not sim:
        pytest.skip("needs the RTL replay binary: --gl-sim or LYREBIRD_BLIND_SIM")
    if not have_sigrok():
        pytest.skip("sigrok-cli missing (the judge decodes with it)")
    # The judge reads chip._gl_pins, which only the gl_shadow plugin records. Importing it here would wrap Chip
    # in the middle of the session, so without the plugin the test is skipped instead.
    if "gl_shadow" not in sys.modules:
        pytest.skip("load the plugin: PYTHONPATH=../test/gl -p gl_shadow")
    from harness import Bench, Fail, run_adapter

    judge_dir = ROUND / ("tests-corrected" if corrected else "tests") / protocol
    sub_dir = ROUND / "submissions" / protocol / "try1"
    work = tmp_path / "submission"
    work.mkdir()
    for published, lib in files.items():
        shutil.copyfile(FIRMWARE / lib, work / published)

    dont = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        j = _load(f"blind_judge_{protocol}_{int(corrected)}", judge_dir / "judge.py")
        adapter = _load(f"blind_adapter_{protocol}", sub_dir / "adapter.py")
    finally:
        sys.dont_write_bytecode = dont

    seed = hashlib.sha256(f"lyrebird-blind-payload|{RANDOMNESS}|{judge_dir.name}".encode()).digest()
    txns = j.transactions(random.Random(int.from_bytes(seed, "big")))
    assert len(txns) >= 3 and len({repr(t) for t in txns}) >= 3, "fewer than three different transactions"
    bench = Bench(max_clks=j.MAX_CLKS)
    state = j.attach(bench)
    try:
        replies = run_adapter(bench, adapter, work, txns, j.TAIL)
    except Fail as e:
        raise AssertionError(f"{protocol}: FAIL: {e}") from e
    except Exception as e:
        if any(Path(f.filename).resolve().is_relative_to(judge_dir.resolve())
               for f in traceback.extract_tb(e.__traceback__)):
            raise
        raise AssertionError(f"{protocol}: exception in the submission:\n{traceback.format_exc()}") from e
    chip = bench.chip
    if chip._gl_why:
        raise AssertionError(f"{protocol}: the chip was changed behind its pins: {chip._gl_why}")
    with tempfile.TemporaryDirectory() as tmp:
        try:
            j.check(state, bench, txns, replies, Path(tmp))
        except Fail as e:
            raise AssertionError(f"{protocol}: FAIL: {e}") from e
    pins = bytearray(chip._gl_pins)      # a copy: the wrong-bit check below must not reach the gl_shadow record
    n = len(pins) // 5
    rc, text = _replay(sim, pins, 1)
    if (rc, text) != (0, f"OK {n}"):
        raise AssertionError(f"{protocol}: the RTL differs from the model: {text}")
    pins[5 * (n // 2) + 2] ^= 8          # the comparison must notice one wrong bit
    rc, text = _replay(sim, pins, 1)
    assert rc == 1 and text.startswith(f"MISMATCH clk {n // 2}:"), f"replay accepted a wrong bit: {text}"
    assert n == clocks, f"{protocol}: {n} clocks, results.md says {clocks}"
    return len(txns), n
