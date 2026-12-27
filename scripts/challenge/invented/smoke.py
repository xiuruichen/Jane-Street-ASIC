"""Before sealing: every test must also run on the chip bench, and refuse a chip that was never programmed.

    python smoke.py SEALED_DIR SIM           needs no firmware
"""
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
FREE = {"out": [13, 14, 15, 0, 1, 2, 3, 4, 5, 6, 7], "in": [8, 9, 10, 11, 12, 0, 1, 2, 3, 4, 5, 6, 7]}


def wires(judge):
    code = f"import sys; sys.path.insert(0, {str(HERE)!r}); import runpy; print(repr(dict(runpy.run_path({str(judge)!r})['WIRES'])))"
    return eval(subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout)


def pins(kinds):
    """Shared wires first, because they fit only P0-P7."""
    used, out = set(), {}
    for n, k in sorted(kinds.items(), key=lambda x: x[1] in FREE):
        out[n] = next(p for p in FREE.get(k, range(8)) if p not in used)
        used.add(out[n])
    return out


bad = 0
for d in sorted(Path(sys.argv[1]).glob("p[0-9][0-9]")):
    kinds = wires(d / "judge.py")
    with tempfile.TemporaryDirectory() as t:
        Path(t, "adapter.py").write_text(f"PINS = {pins(kinds)}\ndef setup(kit): pass\ndef transact(kit, txn): kit.run(3000)\n")
        r = subprocess.run([sys.executable, str(HERE / "chip_run.py"), str(d), t, "--sim", sys.argv[2], "--randomness", "00"],
                           capture_output=True, text=True)
    text = (r.stdout + r.stderr).strip()
    ok = r.returncode == 1 and text.startswith("FAIL:")
    bad += not ok
    print(d.name, len(kinds), "wires", "ok  " if ok else "BAD ", text[-300:].splitlines()[-1][:150])
sys.exit(bool(bad))
