"""Print a hash of the content of each GDS file, leaving out its date stamps.

    python scripts/gds_same.py a.gds b.gds

Two layouts with equal hashes have the same shapes, labels and cells in the same order.
Exit code 1 if the hashes differ. BGNLIB and BGNSTR records hold only dates.
"""
import hashlib
import struct
import sys

BGNLIB, BGNSTR, ENDLIB = 0x01, 0x05, 0x04


def content_hash(path: str) -> tuple[str, int]:
    data = open(path, "rb").read()
    digest, pos, count = hashlib.sha256(), 0, 0
    while True:
        if len(data) < pos + 4:
            raise SystemExit(f"{path}: the file ends before the end of the library")
        length, kind = struct.unpack(">HB", data[pos:pos + 3])
        if length < 4 or pos + length > len(data):
            raise SystemExit(f"{path}: broken record at byte {pos}")
        if kind not in (BGNLIB, BGNSTR):
            digest.update(data[pos:pos + length])
        pos, count = pos + length, count + 1
        if kind == ENDLIB:
            if data[pos:].strip(b"\0"):
                raise SystemExit(f"{path}: data after the end of the library")
            return digest.hexdigest(), count


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit("give two or more GDS files")
    results = [content_hash(p) for p in sys.argv[1:]]
    for path, (digest, count) in zip(sys.argv[1:], results):
        print(digest, count, path)
    sys.exit(len({d for d, _ in results}) > 1)
