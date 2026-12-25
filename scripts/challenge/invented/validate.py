"""Checks a judge before it is sealed. Knows nothing about the chip.

    python validate.py DIR [--reader]        DIR holds judge.py, sheet.md and reference.py (and reader_ref.py)

Prints one line per finding and ends with OK or NOT OK.
"""
import importlib.util
import multiprocessing
import re
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from softbench import run  # noqa: E402
from wires import Fail  # noqa: E402

SEEDS = 20
FORBIDDEN = re.compile(r"^\s*(import|from)\s+(?!wires\b|zlib\b|math\b|__future__\b|dataclasses\b|collections\b|itertools\b|functools\b)(\w+)", re.M)


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[path.stem] = mod
    spec.loader.exec_module(mod)
    return mod


class Silent:
    """Does nothing. Its "out" wires stay at one level."""

    def __init__(self, level):
        self.v = level

    def setup(self, d):
        for n, k in d.w.kind.items():
            if k == "out":
                d.drive(n, self.v)

    def transact(self, d, txn, k):
        yield from d.sleep(3000)


def short(e):
    where = [f for f in traceback.extract_tb(e.__traceback__)][-1]
    return f"{type(e).__name__} in {Path(where.filename).name} line {where.lineno}: {e}"


def check(folder, reader):
    out = []
    for name in ("judge.py", "reader_ref.py" if reader else "reference.py"):
        for m in FORBIDDEN.finditer((folder / name).read_text(encoding="utf-8")):
            out.append(f"{name}: importing {m[2]} is not allowed")
    judge = load(folder / "judge.py")
    device = load(folder / ("reader_ref.py" if reader else "reference.py"))
    longest = 0
    for mode in ("nominal", "min", "max", "random"):
        for seed in range(6 if reader or mode != "random" else SEEDS):
            try:
                w = run(judge, device, seed, mode)
                longest = max(longest, w.t)
            except Fail as e:
                out.append(f"a correct device is refused ({mode} timing, seed {seed}): {e}")
                break
            except Exception as e:
                out.append(f"broke ({mode} timing, seed {seed}): {short(e)}")
                break
    if reader:
        return out, longest
    faults = getattr(device, "FAULTS", {})
    if len(faults) < 6:
        out.append(f"only {len(faults)} planted faults, at least 6 are needed")
    for fault, words in faults.items():
        for seed in range(3):
            try:
                run(judge, device, seed, "nominal", fault)
                out.append(f"planted fault {fault!r} is accepted (seed {seed})")
            except Fail as e:
                if words.lower() not in str(e).lower():
                    out.append(f"planted fault {fault!r} is refused for another reason (seed {seed}): {e}")
            except Exception as e:
                out.append(f"planted fault {fault!r} broke the test (seed {seed}): {short(e)}")
    for v in (0, 1):
        try:
            run(judge, Silent(v), 0)
            out.append(f"a device that does nothing (outputs at {v}) is accepted")
        except Fail:
            pass
        except Exception as e:
            out.append(f"a device that does nothing (outputs at {v}) broke the test: {short(e)}")
    return out, longest


def _child(folder, reader, q):
    try:
        q.put(check(Path(folder), reader))
    except Exception as e:
        q.put(([f"could not be loaded or run: {short(e)}"], 0))


def main():
    folder, reader = Path(sys.argv[1]), "--reader" in sys.argv
    need = ["judge.py", "sheet.md", "reader_ref.py" if reader else "reference.py"]
    missing = [n for n in need if not (folder / n).exists()]
    if missing:
        print("missing files:", *missing)
        found = ["missing files"]
    else:
        q = multiprocessing.Queue()
        p = multiprocessing.Process(target=_child, args=(str(folder), reader, q))
        p.start()
        try:
            found, longest = q.get(timeout=240)
        except Exception:
            found, longest = ["the runs did not end within 240 seconds: some wait never ends without advancing time"], 0
        p.kill()
        for x in found:
            print("-", x[:600])
        print(f"longest run: {longest} ticks")
    print("NOT OK" if found else "OK")
    return bool(found)


if __name__ == "__main__":
    sys.exit(main())
