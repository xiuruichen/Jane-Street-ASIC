"""Check that every Magic illegal overlap is a power stripe crossing the SRAM pin gap.

usage: overlap_check.py <feedback.xml> <final.def> <macro.lef> [...]

Each marker must lie inside the gap between the VDD! and VDDARRAY! pins of one placed macro, inside a column where both
pins exist, and under a VPWR Metal4 stripe that crosses the whole gap. Exit status 1 if any marker does not.
scripts/sram_gap_check.py shows separately that the macros have no metal of their own in those columns.
"""
import collections
import re
import sys

E = 0.011  # Magic grows abutting boxes by one 10 nm step


def pins(text, name):
    body = re.search(r"PIN %s\s.*?END %s" % (re.escape(name), re.escape(name)), text, re.S)[0]
    out, layer = [], None
    for line in body.split("\n"):
        m = re.match(r"\s*LAYER\s+(\S+)", line)
        layer = m[1] if m else layer
        m = re.match(r"\s*RECT\s+([-\d.]+) ([-\d.]+) ([-\d.]+) ([-\d.]+)", line)
        if m and layer == "Metal4":
            out.append(tuple(map(float, m.groups())))
    return out


def main(feedback, deff, lefs):
    macros = {}
    for path in lefs:
        t = open(path).read()
        w, h = map(float, re.search(r"SIZE\s+([\d.]+) BY ([\d.]+)", t).groups())
        a, b = pins(t, "VDD!"), pins(t, "VDDARRAY!")
        y0, y1 = max(r[3] for r in a if r[3] < h - 1), min(r[1] for r in b)
        cols = [(max(p[0], q[0]), min(p[2], q[2])) for p in a if p[3] < h - 1 for q in b if min(p[2], q[2]) > max(p[0], q[0])]
        macros[re.search(r"MACRO\s+(\S+)", t)[1]] = (w, h, y0, y1, cols)
    d = open(deff).read()
    dbu = int(re.search(r"UNITS DISTANCE MICRONS (\d+)", d)[1])
    placed = []
    for name, cell, x, y, orient in re.findall(r"- (\S+) (\S+) .*?FIXED \( (\d+) (\d+) \) (\S+)", d):
        if cell in macros:
            w, h, y0, y1, cols = macros[cell]
            assert orient in ("N", "FS"), orient
            x, y = int(x) / dbu, int(y) / dbu
            lo, hi = (y0, y1) if orient == "N" else (h - y1, h - y0)
            placed.append((name, y + lo, y + hi, [(x + p, x + q) for p, q in cols]))
    stripes = collections.defaultdict(list)
    net = None
    for line in re.search(r"\nSPECIALNETS.*?\nEND SPECIALNETS", d, re.S)[0].split("\n"):
        m = re.match(r"\s*- (\S+)", line)
        net = m[1] if m else net
        m = re.search(r"Metal4 (\d+) (?:\+ SHAPE \S+ )?\( (\d+) (\d+) \) \( (\S+) (\S+) \)", line)
        if m and m[4] in ("*", m[2]) and m[5] != "*":
            half, x, ya, yb = int(m[1]) / 2 / dbu, int(m[2]) / dbu, int(m[3]) / dbu, int(m[5]) / dbu
            stripes[net].append((x - half, min(ya, yb), x + half, max(ya, yb)))
    boxes = []
    for poly in re.findall(r"polygon: \(([^)]*)\)", open(feedback).read()):
        pts = [tuple(map(float, p.split(","))) for p in poly.split(";")]
        xs, ys = zip(*pts)
        boxes.append((min(xs), min(ys), max(xs), max(ys)))
    good, bad = collections.Counter(), []
    for b in boxes:
        hit = [n for n, lo, hi, cols in placed if b[1] >= lo - E and b[3] <= hi + E
               and any(b[0] >= p - E and b[2] <= q + E for p, q in cols)]
        full = [n for n, lo, hi, _ in placed if n in hit
                and any(s[0] <= b[0] + E and s[2] >= b[2] - E and s[1] <= lo and s[3] >= hi for s in stripes["VPWR"])]
        other = [s for n, v in stripes.items() if n != "VPWR" for s in v
                 if s[0] < b[2] - E and s[2] > b[0] + E and s[1] < b[3] - E and s[3] > b[1] + E]
        if len(full) == 1 and not other:
            good[full[0]] += 1
        else:
            bad.append((b, hit, full, other))
    for n, lo, hi, cols in placed:
        print("%-12s gap y %.3f to %.3f, %d columns, %d markers" % (n, lo, hi, len(cols), good[n]))
    print("Metal4 stripes:", {n: len(v) for n, v in stripes.items()})
    print("markers %d, explained %d, not explained %d" % (len(boxes), sum(good.values()), len(bad)))
    for b in bad[:10]:
        print("  ", b)
    return bool(bad) or not boxes


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2], sys.argv[3:]))
