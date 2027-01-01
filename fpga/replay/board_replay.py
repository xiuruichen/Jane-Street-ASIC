"""Play replay files into the chip on the FPGA board and compare its signatures with the recorded ones.

    python3 board_replay.py DEVICE FILE_OR_DIR... [--log results.jsonl] [--baud 2500000]

Runs on the board's own computer with the Python standard library alone. The name of a replay file holds the expected
result: <crc64 of all outputs>-<crc32 of the file>-<clocks>.rp. Exit status 0 only if every run matches.
"""
import argparse
import collections
import fcntl
import json
import os
import select
import struct
import sys
import termios
import time
import tty
from pathlib import Path

WORDS, CREDIT = 1 << 17, 1 << 13              # FIFO size of the harness; words per credit byte
TIOCSBRK, TIOCCBRK = 0x5427, 0x5428           # Linux; the termios module of Python 3.11 lacks them


def open_port(dev, baud):
    fd = os.open(dev, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    if os.isatty(fd):
        tty.setraw(fd)
        a = termios.tcgetattr(fd)
        a[2] = a[2] & ~(termios.CRTSCTS | termios.PARENB | termios.CSTOPB) | termios.CLOCAL | termios.CREAD
        a[4] = a[5] = getattr(termios, f"B{baud}")
        termios.tcsetattr(fd, termios.TCSANOW, a)
        fcntl.ioctl(fd, TIOCSBRK)       # a break resets the harness
        time.sleep(0.01)
        fcntl.ioctl(fd, TIOCCBRK)
        time.sleep(0.01)
        termios.tcflush(fd, termios.TCIOFLUSH)
    return fd


def expected(path):
    sig, crc, clks = Path(path).stem.split("-")
    return int(sig, 16), int(crc, 16), int(clks)


class Link:
    def __init__(self, rfd, wfd=None, words=WORDS, credit=CREDIT):
        self.r, self.w = rfd, rfd if wfd is None else wfd
        self.words, self.credit = words, credit
        self.sent = self.taken = 0              # words
        self.rx = bytearray()
        self.out = bytearray()

    def play(self, files, timeout=60):
        """Yield (file, result dict) in order. Later files are sent while earlier ones run."""
        todo, waiting, last = collections.deque(files), collections.deque(), time.monotonic()
        data, pos = b"", 0
        while todo or waiting or pos < len(data) or self.out:
            if pos >= len(data) and todo and len(waiting) < 64:
                waiting.append(todo.popleft())
                data, pos = Path(waiting[-1]).read_bytes(), 0
            room = min((self.words - 8 - (self.sent - self.taken)) * 4, 16384 - len(self.out), len(data) - pos)
            room -= room % 4
            if room > 0:
                self.out += data[pos:pos + room]
                pos += room
                self.sent += room // 4
            ready_r, ready_w, _ = select.select([self.r], [self.w] if self.out else [], [], 0.05)
            if ready_w:
                del self.out[:os.write(self.w, self.out[:4096])]
            if ready_r:
                got = os.read(self.r, 4096)
                if not got:
                    raise EOFError("the link closed")
                self.rx += got
            while self.rx:
                if self.rx[0] == 0xC5:
                    self.taken += self.credit
                    del self.rx[0]
                elif self.rx[0] == 0x52:
                    if len(self.rx) < 22:
                        break
                    p = bytes(self.rx[1:22])
                    del self.rx[:22]
                    x = 0
                    for b in p:
                        x ^= b
                    if x:
                        raise IOError("damaged reply")
                    if not waiting:
                        raise IOError("a reply without a run")
                    yield waiting.popleft(), {
                        "sig": int.from_bytes(p[:8], "big"), "clks": int.from_bytes(p[8:13], "big"),
                        "crc": int.from_bytes(p[13:17], "big"), "pauses": struct.unpack(">H", p[17:19])[0],
                        "flags": p[19]}
                else:
                    raise IOError(f"unexpected byte {self.rx[0]:#04x} from the board")
                last = time.monotonic()
            if time.monotonic() - last > timeout:
                raise TimeoutError("no answer from the board")


def verdict(path, r):
    sig, crc, clks = expected(path)
    if r["crc"] != crc:
        return "LINK"                           # the words arrived damaged: says nothing about the chip
    if r["flags"] or r["clks"] != clks:
        return "HARNESS"
    return "ok" if r["sig"] == sig else "DIFFERS"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("device")
    ap.add_argument("files", nargs="+")
    ap.add_argument("--log")
    ap.add_argument("--baud", type=int, default=2_500_000)
    a = ap.parse_args()
    files = [f for p in a.files for f in (sorted(Path(p).glob("*.rp")) if Path(p).is_dir() else [Path(p)])]
    log = open(a.log, "w") if a.log else None
    count, clks, paused, t0 = collections.Counter(), 0, 0, time.monotonic()
    for path, r in Link(open_port(a.device, a.baud)).play(files):
        v = verdict(path, r)
        count[v] += 1
        clks += r["clks"]
        paused += r["pauses"] > 0
        if log:
            log.write(json.dumps({"file": path.name, "verdict": v, **r, "sig": f"{r['sig']:016x}"}) + "\n")
        if v != "ok":
            print(v, path.name, r, flush=True)
        if sum(count.values()) % 100 == 0:
            print(f"{sum(count.values())}/{len(files)} {dict(count)} {time.monotonic() - t0:.0f} s", flush=True)
    print(f"{len(files)} runs, {clks} clocks, {paused} paused, {dict(count)}, {time.monotonic() - t0:.0f} s")
    return 0 if files and count["ok"] == len(files) else 1


if __name__ == "__main__":
    sys.exit(main())
