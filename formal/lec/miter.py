"""Build the proof obligations from the two yosys JSON netlists, as BLIF files.

usage: miter.py GOLD.json GATE.json STATE_MAP.json OUTDIR [--x 0|free|defined]

Both designs are cut at every flop and SRAM macro. The free variables are the chip inputs, the state of the netlist's
flops and the SRAM outputs. The RTL state is a function of the netlist state (README.md, "What is proved"). Each output
of main.blif and reset.blif is one obligation: it is 1 where the RTL and the netlist differ, so it must be constant 0.
The names of the obligations go to points.json.

--x 0        every undefined value in the RTL is read as 0
--x free     every undefined value is a free variable of its own
--x defined  the same, under the conditions of defined()
"""
import collections
import json
import random
import sys

TOP = "tt_um_lyrebird"
OPS = {"$_NOT_": "A", "$_BUF_": "A", "$_AND_": "AB", "$_OR_": "AB", "$_XOR_": "AB", "$_XNOR_": "AB", "$_NAND_": "AB",
       "$_NOR_": "AB", "$_ANDNOT_": "AB", "$_ORNOT_": "AB", "$_MUX_": "ABS"}
COVER = {"$_NOT_": "0 1", "$_BUF_": "1 1", "$_AND_": "11 1", "$_OR_": "1- 1\n-1 1", "$_XOR_": "10 1\n01 1",
         "$_XNOR_": "11 1\n00 1", "$_NAND_": "0- 1\n-0 1", "$_NOR_": "00 1", "$_ANDNOT_": "10 1", "$_ORNOT_": "1- 1\n-0 1",
         "$_MUX_": "1-0 1\n-11 1"}
FLOPS = ("$_DFF_P_", "sg13cmos5l_dfrbpq_1", "sg13cmos5l_dfrbpq_2")

NO_LOGIC = ("sg13cmos5l_antennanp", "sg13cmos5l_fill_", "sg13cmos5l_decap_")   # antenna diodes and filler, empty models


def die(m):
    raise SystemExit("miter: " + m)


class Net:
    """One flat design. Signals are strings: prefix + bit number, or c0 / c1 / a free x variable."""

    def __init__(self, path, pre, xmode):
        mods = json.load(open(path))["modules"]
        m = mods[TOP]
        self.pre, self.logic, self.flops, self.macros, self.x = pre, [], [], {}, []
        self.xmode, driver = xmode, {}
        self.ports = {p: (d["direction"], d["bits"]) for p, d in m["ports"].items()}

        def drive(b, who):
            if not isinstance(b, int):
                die(f"{who} drives the constant {b}")
            if b in driver:
                die(f"two drivers on one net: {driver[b]} and {who}")
            driver[b] = who

        for p, (d, bits) in self.ports.items():
            if d == "input":
                for i, b in enumerate(bits):
                    drive(b, f"port {p}[{i}]")
            elif d != "output":
                die(f"port {p} is {d}")
        for n, c in m["cells"].items():
            t = c["type"]
            if t == "$scopeinfo" or t.startswith(NO_LOGIC):
                continue
            con = c["connections"]
            for p, d in c["port_directions"].items():
                if d != "input":
                    for b in con.get(p, []):
                        drive(b, f"{n}.{p}")
            if t in OPS:
                self.logic.append((con["Y"][0], t, [self.sig(con[p][0]) for p in OPS[t]]))
            elif t in FLOPS:
                self.flops.append((n, con["Q"][0] if "Q" in con else None, self.sig(con["D"][0]),
                                   self.sig((con.get("CLK") or con.get("C"))[0]),
                                   self.sig(con["RESET_B"][0]) if "RESET_B" in con else "c1"))
            elif t.startswith("RM_IHPSG13_"):
                self.macros[n] = (t, {p: (c["port_directions"][p], b) for p, b in con.items()})
            elif all(d == "input" for d in c["port_directions"].values()):
                die(f"cell {n} of type {t} was not reduced to gates")
            else:
                die(f"unknown cell {n} of type {t}")
        self.driver = driver
        for _, _, ins in self.logic:
            for s in ins:
                self.need(s)
        for f in self.flops:
            for s in f[2:]:
                self.need(s)
        self.names = collections.defaultdict(list)
        for n, w in m["netnames"].items():
            if w.get("hide_name") and not n.startswith("_"):
                continue
            for i, b in enumerate(w["bits"]):
                self.names[n if len(w["bits"]) == 1 else f"{n}[{i + w.get('offset', 0)}]"] = b

    def sig(self, b):
        if b in ("0", "1"):
            return "c" + b
        if isinstance(b, str):
            if self.pre == "g":
                die("an undefined constant in the netlist")
            self.x.append(f"x{len(self.x)}")
            return self.x[-1] if self.xmode != "0" else "c0"
        return f"{self.pre}{b}"

    def need(self, s):
        if s[0] == self.pre and int(s[1:]) not in self.driver:
            die(f"undriven net {s} is used")

    def find(self, name):
        for n in (name, name[:-3] if name.endswith("[0]") else name + "[0]"):
            if n in self.names:
                return self.names[n]


def defined(op, get):
    """The two conditions under which the RTL never reads an undefined value, on the state that get() returns.

    The first covers the state the chip builds itself and is proved to hold after reset and to be kept. The second is up
    to the host: the DEST register of each engine names no engine above 1 (15 stands for the engine's own RX ring).
    """
    r, h = "core.u_chip.u_rings.", "core.u_chip.u_hostdm.hq_"
    slot = [get(f"{r}slot_r[{i}]") for i in (0, 1)]
    c = [get(f"{h}cnt_q[{i}]") for i in range(3)]
    rd, wr = get(f"{h}rd_q"), get(f"{h}wr_q")
    m0, m1 = get(f"{h}mem[0][43]"), get(f"{h}mem[1][43]")
    two = c[1]
    some = op("$_OR_", c[0], c[1])
    head, other = op("$_MUX_", m0, m1, rd), op("$_MUX_", m1, m0, rd)
    own = [op("$_NAND_", *slot),                                      # slot 0, 1 or 2
           op("$_NOT_", get(f"{r}rdp_e_q[1]")),                       # the ring read in flight is for engine 0 or 1
           op("$_NOT_", c[2]), op("$_NAND_", c[0], c[1]),             # 0, 1 or 2 requests waiting
           op("$_XNOR_", op("$_XOR_", rd, wr), c[0]),
           op("$_NAND_", some, head), op("$_NAND_", two, other)]      # every waiting request is for engine 0 or 1
    host = []
    for e in (0, 1):
        d = [get(f"core.u_chip.u_host.u_regs.g_e[{e}].u_regs.rx_dest_q[{i}]") for i in range(4)]
        host.append(op("$_ORNOT_", op("$_AND_", op("$_AND_", d[0], d[1]), op("$_AND_", d[2], d[3])), d[1]))

    def every(s):
        v = "c1"
        for i in s:
            v = op("$_AND_", v, i)
        return v
    return every(own), every(host)


def build(gold_p, gate_p, map_p, xmode):
    A, B = Net(gold_p, "r", xmode), Net(gate_p, "g", xmode)
    M = json.load(open(map_p))
    cond = "c1"
    info, extra, points, free = collections.Counter(), [], [], []   # extra: added logic, points: (class, name, gold, gate)
    fresh = iter(range(10**9))

    def op(t, *ins):
        s = f"t{next(fresh)}"
        extra.append((s, t, list(ins)))
        return s

    def var(n):
        free.append(n)
        return n

    def alias(b, s):
        extra.append((b, "$_BUF_", [s]))

    # chip pins
    if {p: (d, len(b)) for p, (d, b) in A.ports.items()} != {p: (d, len(b)) for p, (d, b) in B.ports.items()}:
        die("the chip pins differ")
    pin = {}
    for p, (d, bits) in A.ports.items():
        for i in range(len(bits)):
            if d == "input":
                pin[p, i] = var(f"pin_{p}_{i}")
                alias(f"r{bits[i]}", pin[p, i])
                alias(f"g{B.ports[p][1][i]}", pin[p, i])
            else:
                points.append(("output", f"{p}[{i}]", A.sig(bits[i]), B.sig(B.ports[p][1][i])))
    clk, rst = pin["clk", 0], pin["rst_n", 0]

    # flops: every one on both sides must be accounted for exactly once
    af = {f[1]: f for f in A.flops}
    bf = {f[1]: f for f in B.flops}
    if len(af) != len(A.flops) or len(bf) != len(B.flops):
        die("a flop output is missing or shared")
    bname = {}

    def rank(n):
        return (0 if n.startswith("core.") else 1 if n.startswith("_") else 2, len(n), n)
    for n, b in B.names.items():
        if b in bf and (b not in bname or rank(n) < rank(bname[b])):
            bname[b] = n
    for b in bf:
        if b not in bname:
            die(f"flop {bf[b][0]} has no named output")
    gateq = {b: var(f"q{b}") for b in bf}

    def flop(net, table, name):
        b = net.find(name)
        if b not in table:
            die(f"no flop drives {name}")
        return b

    oh = M["one_hot"]
    ohg, ohr = [flop(B, bf, n) for n in oh["gate"]], [flop(A, af, n) for n in oh["gold"]]
    dup = {flop(B, bf, p): flop(B, bf, q) for p, q in M["duplicates"].items()}
    const = [flop(A, af, n) for n in M["gold_constant_0"]]
    unob = [A.find(n) for n in M["unobserved"] if A.find(n) in af]   # some front ends drop these flops
    derived = {}
    for n in M["derived"]:
        b = A.find(n)
        if b is None or b in af:
            die(f"{n} is not combinational in the RTL")
        derived[flop(B, bf, n)] = b
    cone = {f"r{y}": (t, i) for y, t, i in A.logic}

    def next_value(b, mk, memo):
        """The RTL logic of net b, copied, with every flop output replaced by the netlist's D for that flop."""
        def go(s):
            if s[0] != "r":
                if s[0] == "x":
                    die("a derived flop depends on an undefined value")
                return s
            if s not in memo:
                if s in cone:
                    memo[s] = mk(cone[s][0], *[go(i) for i in cone[s][1]])
                elif int(s[1:]) in af and dexp.get(int(s[1:]), ("",))[0] == "flop":
                    memo[s] = dexp[int(s[1:])][1]
                else:
                    die(f"a derived flop depends on {s}, which is not a matched flop")
            return memo[s]
        return go(f"r{b}")
    # the netlist state under the invariant: legal one-hot values only, each copy equal to its original
    val = {b: v for b, v in gateq.items() if b not in dup and b not in ohg and b not in derived}
    e1 = gateq[ohg[1]]
    e2 = op("$_ANDNOT_", gateq[ohg[2]], e1)
    hot = [op("$_NOR_", e1, e2), e1, e2]
    for b, s in zip(ohg, hot):
        val[b] = s
    for p, q in dup.items():
        val[p] = val[q]
    for b, r in derived.items():
        val[b] = f"r{r}"
    for b in bf:
        alias(f"g{b}", val[b])
    # the RTL state as a function of it
    state = {b: "c0" for b in const}
    dexp = {b: ("constant", "c0") for b in const}
    for k, b in enumerate(unob):
        state[b], dexp[b] = var(f"unobserved{k}"), ("unobserved", None)

    def encode(hotbits, k):
        s = "c0"
        for h, code in zip(hotbits, oh["codes"]):
            if code >> k & 1:
                s = op("$_OR_", s, h)
        return s
    for k, b in enumerate(ohr):
        state[b] = encode(hot, k)
        dexp[b] = ("one-hot register", encode([bf[g][2] for g in ohg], k))
    pair = {}
    used, missing = set(ohg) | set(dup) | set(derived), []
    for b in bf:
        if b in used:
            continue
        r = A.find(M["renamed"].get(bname[b], bname[b]))
        if r not in af:
            missing.append(bname[b])
            continue
        if r in state:
            die(f"RTL flop {bname[b]} is matched twice")
        state[r], dexp[r], pair[r] = val[b], ("flop", bf[b][2]), b
    left = [f for f in af if f not in state]
    if missing:
        print(f"netlist flops with no RTL flop of that name: {missing}")
    if left or missing:
        rn = {b: n for n, b in A.names.items()}
        die(f"{len(left)} RTL flops without a counterpart: {[rn.get(b) for b in left][:40]}")
    rname = {}
    for n, b in A.names.items():
        if b in af and (b not in rname or len(n) > len(rname[b])):
            rname[b] = n
    for b in af:
        alias(f"r{b}", state[b])
        if dexp[b][1]:
            points.append((dexp[b][0], rname[b] + ".D", af[b][2], dexp[b][1]))
        if af[b][3] != f"r{A.ports['clk'][1][0]}":
            die(f"RTL flop {rname[b]} is not clocked by clk")
    # the invariant is kept
    d0, d1, d2 = (bf[g][2] for g in ohg)
    one = op("$_AND_", op("$_XOR_", op("$_XOR_", d0, d1), d2), op("$_NAND_", op("$_AND_", d0, d1), d2))
    points.append(("invariant", "one-hot register stays one-hot", "c1", one))
    for p, q in dup.items():
        points.append(("invariant", f"copy {bname[p]} of {bname[q]}", bf[q][2], bf[p][2]))
    memo = {}
    for b, r in derived.items():
        points.append(("invariant", f"{bname[b]} equals its RTL function", next_value(r, op, memo), bf[b][2]))
    for b, f in bf.items():
        points.append(("flop clock", f"{bname[b]}.CLK", clk, f[3]))
        points.append(("flop reset pin", f"{bname[b]}.RESET_B", "c1", f[4]))
    # SRAM macros: same instances, same outputs, every input pin compared
    if {n: t for n, (t, _) in A.macros.items()} != {n: t for n, (t, _) in B.macros.items()}:
        die(f"the SRAM macros differ: {sorted(A.macros)} and {sorted(B.macros)}")
    for n, (t, pa) in A.macros.items():
        pb = B.macros[n][1]
        if set(pa) != set(pb):
            die(f"{n}: pins differ {set(pa) ^ set(pb)}")
        for p, (d, bits) in pa.items():
            if len(bits) != len(pb[p][1]):
                die(f"{n}.{p}: widths differ")
            for i, (x, y) in enumerate(zip(bits, pb[p][1])):
                if d == "output":
                    v = var(f"mem_{n.replace('.', '_')}_{p}_{i}")
                    alias(f"r{x}", v)
                    alias(f"g{y}", v)
                else:
                    points.append(("SRAM pin", f"{n}.{p}[{i}]", A.sig(x), B.sig(y)))
    free += A.x if xmode != "0" else []
    if xmode == "defined":
        own, host = defined(op, lambda n: f"r{flop(A, af, n)}")
        kept, _ = defined(op, lambda n: af[flop(A, af, n)][2])
        points.append(("definedness", "the condition on the chip's own state is kept", "c1", kept))
        cond = op("$_AND_", own, host)
        points = [(c, n, op("$_AND_", cond, x), op("$_AND_", cond, y)) for c, n, x, y in points]
    info.update(rtl_flops=len(af), netlist_flops=len(bf), one_to_one=sum(v[0] == "flop" for v in dexp.values()), constants=len(const),
                one_hot_rtl=len(ohr), one_hot_netlist=len(ohg), copies=len(dup), derived=len(derived), unobserved=len(unob), macros=len(A.macros), x_bits=len(A.x))
    logic = [(f"r{y}", t, i) for y, t, i in A.logic] + [(f"g{y}", t, i) for y, t, i in B.logic] + extra

    # reset: the netlist alone, from any state at all, reaches the invariant after three clocks with rst_n low
    fs = [(f"g{y}", t, i) for y, t, i in B.logic]
    ralias = [(f"g{B.ports[p][1][i]}", "$_BUF_", [pin[p, i]]) for p, i in pin] + [(f"g{b}", "$_BUF_", [gateq[b]]) for b in bf]
    for n, (t, pb) in B.macros.items():
        for p, (d, bits) in pb.items():
            if d == "output":
                ralias += [(f"g{y}", "$_BUF_", [f"mem_{n.replace('.', '_')}_{p}_{i}"]) for i, y in enumerate(bits)]
    s1, s2 = (flop(B, bf, n) for n in M["reset_sync"])
    rex, rp = [], []

    def rop(t, *ins):
        s = f"u{len(rex)}"
        rex.append((s, t, list(ins)))
        return s
    # clear is active high: 1 after two clocks with rst_n low
    rp.append(("reset", "clock 1: first synchroniser flop is 1", "c1", rop("$_OR_", rst, bf[s1][2])))
    rp.append(("reset", "clock 2: clear is 1", "c1", rop("$_ORNOT_", bf[s2][2], gateq[s1])))
    noclear = rop("$_NOT_", gateq[s2])
    one = rop("$_AND_", rop("$_XOR_", rop("$_XOR_", d0, d1), d2), rop("$_NAND_", rop("$_AND_", d0, d1), d2))
    rp.append(("reset", "clock 3: one-hot register is legal", "c1", rop("$_OR_", noclear, one)))
    for p, q in dup.items():
        rp.append(("reset", f"clock 3: copy {bname[p]} equals its original", "c1",
                   rop("$_OR_", noclear, rop("$_XNOR_", bf[p][2], bf[q][2]))))
    memo = {}
    for b, r in derived.items():
        rp.append(("reset", f"clock 3: {bname[b]} equals its RTL function", "c1",
                   rop("$_OR_", noclear, rop("$_XNOR_", bf[b][2], next_value(r, rop, memo)))))
    ok, _ = defined(rop, lambda n: bf[pair[flop(A, af, n)]][2])
    rp.append(("reset", "clock 3: the chip's own state makes the RTL defined", "c1", rop("$_OR_", noclear, ok)))
    return dict(logic=logic, free=free, points=points, cond=cond), dict(logic=fs + ralias + rex, free=[f for f in free if f[0] != "x"], points=rp, cond="c1"), info, bname


def order(logic, roots):
    """Topological order of the logic the roots need. A combinational loop is an error."""
    d = {}
    for o, t, i in logic:
        if o in d:
            die(f"signal {o} is defined twice")
        d[o] = (t, i)
    out, state = [], {}
    for r in roots:
        st = [(r, 0)]
        while st:
            s, k = st.pop()
            if s not in d or (k == 0 and state.get(s) == 2):
                continue
            if k == 0:
                if state.get(s) == 1:
                    die(f"combinational loop at {s}")
                state[s] = 1
            i = d[s][1]
            if k < len(i):
                st.append((s, k + 1))
                if state.get(i[k]) == 1:
                    die(f"combinational loop at {i[k]}")
                if state.get(i[k]) != 2:
                    st.append((i[k], 0))
            else:
                state[s] = 2
                out.append((s, *d[s]))
    return out


def simulate(prob, seqn, rounds=4, width=512, seed=1):
    """Random values: a quick look for wrong points, and their names."""
    rng, full, bad, met = random.Random(seed), (1 << width) - 1, {}, 0
    for _ in range(rounds):
        v = {"c0": 0, "c1": full}
        for f in prob["free"]:
            v[f] = rng.getrandbits(width)
        for o, t, i in seqn:
            a = v[i[0]]
            b = v[i[1]] if len(i) > 1 else 0
            v[o] = {"$_NOT_": lambda: full ^ a, "$_BUF_": lambda: a, "$_AND_": lambda: a & b, "$_OR_": lambda: a | b,
                    "$_XOR_": lambda: a ^ b, "$_XNOR_": lambda: full ^ a ^ b, "$_NAND_": lambda: full ^ (a & b),
                    "$_NOR_": lambda: full ^ (a | b), "$_ANDNOT_": lambda: a & (full ^ b),
                    "$_ORNOT_": lambda: a | (full ^ b), "$_MUX_": lambda: (a & (full ^ v[i[2]])) | (b & v[i[2]])}[t]()
        met += bin(v[prob["cond"]]).count("1")
        for k, (c, n, x, y) in enumerate(prob["points"]):
            if v[x] != v[y]:
                bad[k] = (c, n)
    if not met:
        die("no random state meets the conditions, the proof could be empty")
    return bad, met


def blif(path, prob, seqn):
    """One output per point, 1 where the two sides differ."""
    with open(path, "w") as f:
        f.write(".model m\n.inputs " + " \\\n".join(prob["free"]) + "\n.outputs " +
                " \\\n".join(f"o{k}" for k in range(len(prob["points"]))) + "\n.names c0\n.names c1\n1\n")
        for o, t, i in seqn:
            f.write(f".names {' '.join(i)} {o}\n{COVER[t]}\n")
        for k, (_, _, x, y) in enumerate(prob["points"]):
            f.write(f".names {x} {y} o{k}\n10 1\n01 1\n" if x != y else f".names o{k}\n")
        f.write(".end\n")


if __name__ == "__main__":
    a = sys.argv[1:]
    xmode = a[a.index("--x") + 1] if "--x" in a else "free"
    main, reset, info, _ = build(a[0], a[1], a[2], xmode)
    print("state:", dict(info))
    res = {}
    for name, prob in (("main", main), ("reset", reset)):
        seqn = order(prob["logic"], [prob["cond"]] + [s for p in prob["points"] for s in p[2:]])
        bad, met = simulate(prob, seqn)
        cnt = collections.Counter(p[0] for p in prob["points"])
        print(f"{name}: {len(prob['points'])} points {dict(cnt)}, {len(prob['free'])} free variables, {len(seqn)} gates; "
              f"{len(bad)} wrong in random simulation, {met} vectors meet the conditions")
        for k, (c, n) in list(bad.items())[:20]:
            print(f"  differs: {c}: {n}")
        blif(f"{a[3]}/{name}.blif", prob, seqn)
        res[name] = [list(p[:2]) for p in prob["points"]]
    json.dump(res, open(f"{a[3]}/points.json", "w"))
