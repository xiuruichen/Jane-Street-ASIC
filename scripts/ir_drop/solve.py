"""Static voltage drop on the power grid of a hardened layout, solved from the extracted shapes.

usage: solve.py grid.json VOLT label=power_report [label=power_report ...]
Method, limits and results: docs/verification/voltage-drop.md
"""
import bisect
import collections
import json
import re
import sys

import numpy as np
import scipy.sparse as sp
from scipy.sparse.linalg import splu

STRAPS = {}
CUT = {"Metal1": "Via1", "Metal2": "Via2", "Metal3": "Via3"}     # cut layer above each metal
MARGIN = 120.0                                # mV between the nominal supply (1.2 V) and the sign-off corner (1.08 V)


def read_power(path):
    out = {}
    for ln in open(path):
        f = ln.split()
        if len(f) == 5 and re.match(r"^-?[\d.]+e[-+]\d+$", f[3]):
            out[f[4].replace("\\", "")] = float(f[3])
    return out


def grid(d, net):
    """Nodes on Metal4 stripes and Metal1 rails, one resistor between neighbours, one per via stack."""
    u, res = d["u"], d["res"]                 # ohm per square and per cut, from the technology in the layout database
    other = {s[1] for s in d["shapes"] if s[0] == net} - {"Metal1", "Metal4"}
    assert not other, ("power wires on layers the grid does not model", other)
    m4 = [s for s in d["shapes"] if s[0] == net and s[1] == "Metal4"]
    m1 = [s for s in d["shapes"] if s[0] == net and s[1] == "Metal1"]
    stacks = collections.defaultdict(dict)
    for n, bot, top, x, y, cuts, _ in d["vias"]:
        if n == net:
            stacks[(x, y)][bot] = cuts
    assert all(set(v) == {"Metal1", "Metal2", "Metal3"} for v in stacks.values()), "incomplete via stack"
    on4 = [{s[3], s[5]} for s in m4]
    on1 = [{s[2], s[4]} for s in m1]
    links = []
    for (x, y), c in stacks.items():
        i = [k for k, s in enumerate(m4) if s[2] <= x <= s[4] and s[3] <= y <= s[5]]
        j = [k for k, s in enumerate(m1) if s[2] <= x <= s[4] and s[3] <= y <= s[5]]
        assert len(i) == 1 and len(j) == 1, (x, y, i, j)
        on4[i[0]].add(y); on1[j[0]].add(x)
        links.append((i[0], y, j[0], x, sum(res[CUT[bot]] / k for bot, k in c.items())))
    for k, s in enumerate(m4):                # taps for the macros
        on4[k].update(range(s[3], s[5], 5 * u))
    pos4 = [sorted(v) for v in on4]; pos1 = [sorted(v) for v in on1]
    base, n = {}, 0
    for t, p in (("4", pos4), ("1", pos1)):
        for k, v in enumerate(p):
            base[t, k] = n; n += len(v)
    R = []
    for t, p, shapes, lay in (("4", pos4, m4, "Metal4"), ("1", pos1, m1, "Metal1")):
        for k, v in enumerate(p):
            s = shapes[k]; w = min(s[4] - s[2], s[5] - s[3])
            R += [(base[t, k] + a, base[t, k] + a + 1, res[lay] * (v[a + 1] - v[a]) / w) for a in range(len(v) - 1)]
    R += [(base["4", i] + pos4[i].index(y), base["1", j] + pos1[j].index(x), r) for i, y, j, x, r in links]
    return m4, m1, pos4, pos1, base, n, R


def tap(I, b, p, q, cur):
    """Split a current between the two nodes around position q."""
    k = min(max(bisect.bisect_left(p, q), 1), len(p) - 1)
    f = min(max((q - p[k - 1]) / (p[k] - p[k - 1]), 0), 1)
    I[b + k - 1] += cur * (1 - f); I[b + k] += cur * f


def solve(d, net, power, volt, feed):
    m4, m1, pos4, pos1, base, n, R = grid(d, net)
    I = np.zeros(n); used = 0.0
    rows = collections.defaultdict(list)
    for k, s in enumerate(m1):
        rows[(s[3] + s[5]) // 2].append(k)
    for name, _, x0, y0, x1, y1 in d["insts"]:
        p = power.get(name.replace("\\", ""), 0.0)
        if not p:
            continue
        x = (x0 + x1) // 2
        ks = [k for y in (y0, y1) for k in rows.get(y, []) if m1[k][2] <= x <= m1[k][4]]
        assert ks, ("cell has no rail", name, net)
        for k in ks:
            tap(I, base["1", k], pos1[k], x, p / volt / len(ks))
        used += p
    for m in d["macros"]:
        hit = []
        for p in (p for p in m["pins"] if p[1] == net):
            k = [k for k, s in enumerate(m4) if max(s[2], p[3]) < min(s[4], p[5]) and max(s[3], p[4]) < min(s[5], p[6])]
            if k:                             # a pin shape without its own stripe is fed inside the macro
                hit.append((k[0], (p[4] + p[6]) // 2))
        STRAPS[m["name"], net] = (len(hit), sum(p[1] == net for p in m["pins"]))
        for k, y in hit:
            tap(I, base["4", k], pos4[k], y, power[m["name"]] / volt / len(hit))
        used += power[m["name"]]
    total = sum(power.values())
    assert abs(used - total) < 1e-3 * total, ("power not placed on the grid", used, total)
    fixed = np.zeros(n, bool)
    for k, v in enumerate(pos4):
        if feed in ("bottom", "both"): fixed[base["4", k]] = True
        if feed in ("top", "both"): fixed[base["4", k] + len(v) - 1] = True
    a = np.array([r[0] for r in R]); b = np.array([r[1] for r in R]); g = 1 / np.array([r[2] for r in R])
    G = sp.coo_matrix((np.r_[g, g, -g, -g], (np.r_[a, b, a, b], np.r_[a, b, b, a])), (n, n)).tocsc()
    from scipy.sparse.csgraph import connected_components
    nc, lab = connected_components(G)
    assert set(lab) == set(lab[fixed]), "an island has no supply"
    free = ~fixed
    V = np.zeros(n); V[free] = splu(G[free][:, free]).solve(I[free])
    back = -(G @ V)[fixed].sum() + I[fixed].sum()
    assert abs(back - I.sum()) < 1e-9 + 1e-6 * I.sum(), "current is not conserved"
    return V.max(), I.sum(), used, n, nc


def selftest():
    """Four cases with a known answer, so that a wrong solver cannot pass quietly."""
    um = 1000
    def case(cells, x1=100):
        # one 2 um wide, 1000 um tall stripe crossed by one rail at y = 500 um
        v = [["P", a, b, 50 * um, 500 * um, 5, ""] for a, b in
             (("Metal1", "Metal2"), ("Metal2", "Metal3"), ("Metal3", "Metal4"))]
        return {"u": um, "res": {"Metal1": 0.135, "Metal4": 0.103, "Via1": 20, "Via2": 20, "Via3": 20}, "vias": v, "macros": [], "insts": cells,
                "shapes": [["P", "Metal4", 49 * um, 0, 51 * um, 1000 * um, ""],
                           ["P", "Metal1", 0, 499 * um, x1 * um, 501 * um, ""]]}
    d = case([["c", "m", 49 * um, 500 * um, 51 * um, 504 * um]])
    half, via = 0.103 * 500 / 2, 3 * 20 / 5                      # ohm
    for feed, want in (("bottom", half + via), ("both", half / 2 + via)):
        got = solve(d, "P", {"c": 1e-3}, 1.0, feed)[0]
        assert abs(got - 1e-3 * want) < 1e-9, (feed, got, want)
    d = case([["c", "m", 99 * um, 500 * um, 101 * um, 504 * um]], 200)
    got = solve(d, "P", {"c": 1e-3}, 1.0, "bottom")[0]           # plus 50 um of rail, 2 um wide
    assert abs(got - 1e-3 * (half + via + 0.135 * 50 / 2)) < 1e-9, got
    d = case([["c", "m", 49 * um, 500 * um, 51 * um, 504 * um]]); d["vias"] = []
    try:
        solve(d, "P", {"c": 1e-3}, 1.0, "both")
    except AssertionError as e:
        assert "island" in str(e)
    else:
        raise SystemExit("a rail without vias was not reported")
    print("selftest: 4 cases pass")


if __name__ == "__main__":
    selftest()
    d = json.load(open(sys.argv[1])); volt = float(sys.argv[2])
    print("| Activity | Power | Supply enters from | VPWR | VGND | Total, share of the 120 mV margin |\n|---|---|---|---|---|---|")
    for f in sys.argv[3:]:
        label, path = f.split("=", 1)
        pw = read_power(path)
        for feed in ("both", "bottom", "top"):
            r = {net: solve(d, net, pw, volt, feed)[0] * 1e3 for net in ("VPWR", "VGND")}
            t = sum(r.values())
            print(f"| {label} | {1e3 * sum(pw.values()):.1f} mW | {feed + (' ends' if feed == 'both' else ' end only')} "
                  f"| {r['VPWR']:.1f} mV | {r['VGND']:.1f} mV | {t:.1f} mV, {100 * t / MARGIN:.0f} % |")
    print("\nMacro supply shapes with a stripe on top (hit, all):", STRAPS)
