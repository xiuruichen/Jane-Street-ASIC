"""RTL runner, lockstep compare and the SPI reply decoder for the chip_random campaigns.

The RTL is driven by replay.cpp (pins in, outputs out). Replies are decoded here from the RTL's own MISO bit
(uo_out[7]), never from the model. Helper calls take the binary path explicitly, so planted-fault builds can reuse
the same code.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORK = Path(os.environ.get("CS_WORK", str(Path.home() / "scoreboard-build" / "work")))


def rtl_run(binary: Path, seed: int, ui: list[int], uio: list[int],
            ctl: list[int] | None = None) -> list[tuple[int, int, int]]:
    """Drive the RTL with the pin lists and return (uo_out, uio_out, uio_oe) for every clk.
    ctl = control byte per clk (bit 0 rst_n, bit 1 ena); None = 3 on every clk."""
    WORK.mkdir(parents=True, exist_ok=True)
    tag = f"{binary.name}_{seed}_{os.getpid()}"
    inp, outp = WORK / f"in_{tag}.bin", WORK / f"out_{tag}.bin"
    data = bytearray(3 * len(ui))
    data[0::3] = bytes(ui)
    data[1::3] = bytes(uio)
    data[2::3] = bytes(ctl) if ctl is not None else b"\x03" * len(ui)
    inp.write_bytes(bytes(data))
    res = subprocess.run([str(binary), str(seed), str(inp), str(outp)], capture_output=True, text=True)
    if res.returncode != 0 or not res.stdout.startswith("DONE"):
        raise RuntimeError(f"replay failed: {res.stderr}")
    raw = outp.read_bytes()
    if len(raw) != 3 * len(ui):
        raise RuntimeError(f"replay wrote {len(raw)} bytes for {len(ui)} clks")
    inp.unlink()
    outp.unlink()
    return list(zip(raw[0::3], raw[1::3], raw[2::3]))


def lockstep(exp: list[tuple[int, int, int]], got: list[tuple[int, int, int]]) -> tuple[int, int | None]:
    """Return (number of clks that differ, first differing clk or None)."""
    bad = [i for i, (a, b) in enumerate(zip(exp, got)) if a != b]
    return len(bad), (bad[0] if bad else None)


def miso_bits(out: list[tuple[int, int, int]], fr, n: int) -> list[int]:
    """Data bits of a frame from the RTL outputs: edge e (e >= 8*hdr_len) is sampled from uo_out[7] one clk
    before its SCK rise (docs/host.md: the master samples the output present just before the rise)."""
    start = 8 * fr.hdr_len
    edges = fr.rises[start:start + n]
    return [(out[r - 1][0] >> 7) & 1 for r in edges]


def words_from_bits(bits: list[int]) -> list[int]:
    """Whole 32-bit words, MSB first. A partial word is dropped (an aborted read yields only complete words)."""
    res = []
    for w in range(len(bits) // 32):
        v = 0
        for b in bits[32 * w:32 * w + 32]:
            v = v << 1 | b
        res.append(v)
    return res


def read_words(out, fr) -> list[int]:
    """The complete data words the host read in frame fr."""
    return words_from_bits(miso_bits(out, fr, fr.rx_bits))


def smoke() -> None:
    """Clean RTL vs model on a short stimulus with a known register read (ID = 'PLYG')."""
    import sys
    sys.path.insert(0, str(HERE))
    from bench import Bench, eng_reg, DIV
    binary = Path(os.environ["CS_BIN"])
    b = Bench(7)
    b.idle(10)
    fr_id = b.read_reg(0x0000, 1)
    b.write_reg(eng_reg(0, DIV), [3])
    fr_div = b.read_reg(eng_reg(0, DIV), 1)
    b.idle(30)
    out = rtl_run(binary, 7, b.ui, b.uio)
    n, first = lockstep(b.exp, out)
    ids = words_from_bits(miso_bits(out, fr_id, 32))
    divs = words_from_bits(miso_bits(out, fr_div, 32))
    print("clks", len(out), "lockstep mismatches", n, "first", first)
    print("ID read", [hex(x) for x in ids], "DIV read", [hex(x) for x in divs])


if __name__ == "__main__":
    smoke()
