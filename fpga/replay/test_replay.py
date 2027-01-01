"""Check the replay harness in simulation: correct runs match, and every kind of error is reported as such.

    python test_replay.py SIM WORDS FILE...        SIM: sim_top.cpp around replay_core; WORDS: size of its FIFO
"""
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from board_replay import Link, verdict

MOSI = 1 << 5                                   # ui_in[5]

sim, words, files = sys.argv[1], int(sys.argv[2]), [Path(f) for f in sys.argv[3:]]


def play(files, seed=1):
    p = subprocess.Popen([sim, str(seed)], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        link = Link(p.stdout.fileno(), p.stdin.fileno(), words, words // 16)
        return [(verdict(f, r), r) for f, r in link.play(files)]
    finally:
        p.kill()


files.sort(key=lambda f: f.stat().st_size)
got = play(files)
for f, (v, r) in zip(files, got):
    print(v, f.name, f.stat().st_size // 4, "words,", r["pauses"], "pauses")
assert len(got) == len(files) and all(v == "ok" for v, _ in got)
for f, (_, r) in zip(files, got):
    n = f.stat().st_size // 4
    assert n > words * 3 // 4 or not r["pauses"], "a run that is complete before it begins does not pause"
    assert n <= words or r["pauses"], "a run larger than the FIFO pauses on this slow link"

with tempfile.TemporaryDirectory() as tmp:
    f = files[0]
    w = list(struct.unpack(f"<{f.stat().st_size // 4}I", f.read_bytes()))
    sig, crc, clks = f.stem.split("-")

    def variant(name, data):
        (Path(tmp) / name).write_bytes(struct.pack(f"<{len(data)}I", *data))
        return Path(tmp) / name

    flipped = variant(f"{int(sig, 16) ^ 1 << 40:016x}-{crc}-{clks}.rp", w)
    assert play([flipped, f])[0][0] == "DIFFERS", "one wrong bit in the expected signature"
    k = next(i for i in range(len(w) // 2, len(w)) if w[i] >> 16 > 1)
    damaged = variant(f.name, w[:k] + [w[k] ^ 0x8000] + w[k + 1:])
    assert [v for v, _ in play([damaged, f])] == ["LINK", "ok"], "a damaged word on the link; the next run is unharmed"
    # Valid checksum, but every host data bit is inverted: a chip that gets another program must give another signature.
    other = [v ^ MOSI if v >> 16 else v for v in w]           # without the command words
    icrc = 0xFFFFFFFF
    for v in other:
        for i in range(31, -1, -1):
            icrc = (icrc << 1 & 0xFFFFFFFF) ^ (0x04C11DB7 if (icrc >> 31 ^ v >> i) & 1 else 0)
    assert play([variant(f"{sig}-{icrc:08x}-{clks}.rp", other)])[0][0] == "DIFFERS", "another program"
print(f"replay harness: {len(files)} runs match; wrong signature, other program and damaged link are told apart")
