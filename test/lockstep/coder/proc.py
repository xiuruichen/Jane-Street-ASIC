"""Driver for the standalone CRC / line-coder Verilator process (build/coder_proc, built on demand)."""
from __future__ import annotations

import atexit
import subprocess
import threading
from pathlib import Path

from spec import NIN, NOUT, pack_in, unpack_out

HERE = Path(__file__).resolve().parent
BIN = HERE / "build" / "coder_proc"
_LOCK = threading.Lock()


def build() -> None:
    subprocess.run(["make", "-C", str(HERE)], check=True, stdout=subprocess.DEVNULL)


class Proc:
    def __init__(self):
        if not BIN.exists() or subprocess.run(["make", "-q", "-C", str(HERE)], stdout=subprocess.DEVNULL).returncode:
            build()
        self.p = subprocess.Popen([str(BIN)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
        atexit.register(self.close)

    def close(self) -> None:
        if self.p.poll() is None:
            self.p.stdin.write("Q\n")
            self.p.stdin.flush()
            self.p.wait(timeout=10)

    def run(self, ins: list[dict], seed: int | None = 1) -> list[tuple[dict, dict]]:
        """Run the clks in `ins` (dicts of spec.IN_FIELDS). seed: fresh randomized model; None: continue."""
        out = []
        for i in range(0, len(ins), 256):  # keep each round trip well below the pipe buffer
            chunk = ins[i:i + 256]
            head = f"B {len(chunk)} {seed}" if (i == 0 and seed is not None) else f"C {len(chunk)}"
            lines = [head] + [" ".join(f"{w:x}" for w in pack_in(**d)) for d in chunk]
            self.p.stdin.write("\n".join(lines) + "\n")
            self.p.stdin.flush()
            for _ in chunk:
                pre = unpack_out([int(x, 16) for x in self.p.stdout.readline().split()])
                post = unpack_out([int(x, 16) for x in self.p.stdout.readline().split()])
                out.append((pre, post))
        return out


_PROC: Proc | None = None


def proc() -> Proc:
    global _PROC
    if _PROC is None:
        _PROC = Proc()
    return _PROC
