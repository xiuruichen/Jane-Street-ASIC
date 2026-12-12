"""Driver for the standalone dmem_rings Verilator processes (build/n<N>/dmem_proc, built on demand)."""
from __future__ import annotations

import atexit
import subprocess
from pathlib import Path

import dmem_spec as spec

HERE = Path(__file__).resolve().parent


class Proc:
    def __init__(self, n: int):
        self.n = n
        target = f"build/n{n}/dmem_proc"
        subprocess.run(["make", "-C", str(HERE), target], check=True, stdout=subprocess.DEVNULL)
        self.p = subprocess.Popen([str(HERE / target)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                  bufsize=1)
        atexit.register(self.close)

    def close(self) -> None:
        if self.p.poll() is None:
            self.p.stdin.write("Q\n")
            self.p.stdin.flush()
            self.p.wait(timeout=10)

    def run(self, ins: list[dict], seed: int = 1) -> list[tuple[dict, dict]]:
        out = []
        n = self.n
        for i in range(0, len(ins), 128):
            chunk = ins[i:i + 128]
            head = f"B {len(chunk)} {seed}" if i == 0 else f"C {len(chunk)}"
            lines = [head] + [" ".join(f"{w:x}" for w in spec.pack_in(n, **d)) for d in chunk]
            self.p.stdin.write("\n".join(lines) + "\n")
            self.p.stdin.flush()
            for _ in chunk:
                pre = spec.unpack_out(n, [int(x, 16) for x in self.p.stdout.readline().split()])
                post = spec.unpack_out(n, [int(x, 16) for x in self.p.stdout.readline().split()])
                out.append((pre, post))
        return out


_P: dict[int, Proc] = {}


def proc(n: int) -> Proc:
    if n not in _P:
        _P[n] = Proc(n)
    return _P[n]
