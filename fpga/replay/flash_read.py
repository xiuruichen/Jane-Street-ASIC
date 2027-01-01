"""Lyrebird on the FPGA board reads the board's own flash memory chip, and the contents are compared with a file.

    python3 flash_read.py DEVICE --expect FILE [--addr 0] [--bytes N] [--rdid 0102194d0180]

The firmware is sw/firmware/nrf24l01_xfer.pasm, unchanged: one command byte, then N bytes, on an SPI bus. Only two flash
commands are ever sent: 9F (read the identification) and 03 (read data). Standard library only. Exit status 0 if the
identification and every byte are right.
"""
import argparse
import hashlib
import os
import select
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "sw"), str(ROOT / "fpga")]

from board import BoardHost, self_test  # noqa: E402
from board_replay import open_port  # noqa: E402
from lyrebird.asm import assemble  # noqa: E402
from lyrebird.spi_target import CMD_RX_POP, CMD_TX_PUSH  # noqa: E402

FIRMWARE = ROOT / "sw/firmware/nrf24l01_xfer.pasm"
BLOCK = 124                                     # the firmware sends at most 127 bytes after the command: 3 are address


class Port:
    """The serial port as BoardHost wants it."""

    def __init__(self, dev, baud):
        self.fd = open_port(dev, baud)

    def write(self, data):
        while data:
            select.select([], [self.fd], [])
            data = data[os.write(self.fd, data):]

    def read(self, n, timeout=2.0):
        got, end = b"", time.monotonic() + timeout
        while len(got) < n and select.select([self.fd], [], [], max(0, end - time.monotonic()))[0]:
            got += os.read(self.fd, n - len(got))
        return got


def command(h, cmd, data):
    """One flash command through engine 0. Returns the bytes that came back for ``data``.

    All frames go out in one piece. The chip's buffers hold two words, so words go in pairs; the serial line needs far
    longer for the frame that fetches a pair than the engine needs to transfer it."""
    assert cmd in (0x9F, 0x03) and len(data) < 128
    words = [len(data) << 8 | cmd, *data]
    out, take = b"", []
    for i in range(0, len(words), 2):
        pair = words[i:i + 2]
        push = bytes([CMD_TX_PUSH, 0]) + b"".join(w.to_bytes(4, "big") for w in pair)
        pop = bytes([CMD_RX_POP, 0, 0]) + bytes(4 * len(pair))
        for frame in (push, b"", b"", pop):     # an empty frame is only a pause
            out += len(frame).to_bytes(2, "little") + frame
        take.append((len(push) + 3, len(pair)))
    h.port.write(out)
    reply, got = h.port.read(sum(skip + 4 * n for skip, n in take)), []
    if len(reply) != sum(skip + 4 * n for skip, n in take):
        raise TimeoutError("the board did not answer")
    for skip, n in take:
        got += [int.from_bytes(reply[skip + 4 * k:skip + 4 * k + 4], "big") for k in range(n)]
        reply = reply[skip + 4 * n:]
    if any(w > 255 for w in got):
        raise IOError("a word that the firmware cannot have sent")
    return bytes(got[1:])


def start(h):
    self_test(h)
    prog = assemble(FIRMWARE.read_text())
    h.halt(3)
    h.load_program(0, prog.words)
    h.configure(0, prog.config)
    h.restart(1)
    h.start(1)
    command(h, 0x9F, bytes(6))                  # the first clocks after the FPGA's start do not reach the flash


def read(h, addr, n):
    for a in range(addr, addr + n, BLOCK):
        yield command(h, 0x03, a.to_bytes(3, "big") + bytes(min(BLOCK, addr + n - a)))[3:]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("device")
    ap.add_argument("--expect", required=True)
    ap.add_argument("--addr", type=lambda s: int(s, 0), default=0)
    ap.add_argument("--bytes", type=int)
    ap.add_argument("--rdid", default="0102194d0180")
    ap.add_argument("--baud", type=int, default=2_500_000)
    a = ap.parse_args()
    want = Path(a.expect).read_bytes()[:a.bytes]
    if not want:
        ap.error("nothing to compare")
    h = BoardHost(Port(a.device, a.baud))
    start(h)
    print("self-test passed: data memory, both program memories, both engines")
    rdid = command(h, 0x9F, bytes(6)).hex()
    print("identification", rdid, "ok" if rdid == a.rdid else f"expected {a.rdid}", flush=True)
    t0 = time.monotonic()
    got = b"".join(read(h, a.addr, len(want)))
    wrong = sum(x != y for x, y in zip(got, want))
    print(f"{len(got)} bytes from {a.addr:#x}, {wrong} wrong, {time.monotonic() - t0:.0f} s")
    print("sha256", hashlib.sha256(got).hexdigest(), "expected", hashlib.sha256(want).hexdigest())
    return 0 if got == want and rdid == a.rdid else 1


if __name__ == "__main__":
    sys.exit(main())
