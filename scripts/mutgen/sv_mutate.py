"""Structured mutant generator over a token stream of one SystemVerilog file.

Why not mcy / yosys `mutate`: they mutate the elaborated netlist with bit-level inv / const0 / const1 / cnot only.
That cannot express operator swaps, constant +-1, mux-arm swaps or dropped assignments, and a netlist survivor is far
harder to argue equivalent than a one-line RTL change. Verilator's JSON AST only locates the operator token itself
(no expression or statement extents) and has generate loops unrolled, so it cannot drive source-level edits either.
This module therefore tokenizes the source (comments blanked, offsets preserved) and derives expression and
statement extents with a small bracket-depth scanner.

Operators (op names are stable ids used in the reports):
  binop      swap a binary operator: + - | & ^ == != < <= > >= && || << >> *
  redswap    swap a unary reduction operator (&x -> |x, ^x -> &x)
  notdrop    drop a unary ~ or !
  const_inc / const_dec / const_flip   constant +1, -1, top-bit flip (sized literals) ; '0 <-> '1
  stuck0 / stuck1                      right-hand side of an assignment replaced by '0 / '1
  use0 / use1                          one read of a signal replaced by 1'b0 / 1'b1 (stuck-at on a use)
  cond_neg / cond_true / cond_false    `if (c)` -> `if (!(c))` / `if (1'b1)` / `if (1'b0)`
  tern_neg / tern_swap                 ternary condition negated / arms swapped (mux-arm swap)
  drop                                 a procedural assignment statement removed

Never mutated: the module header (ports, parameters), declarations without initializer, `unused_ok` lines,
comments, `for` headers, and assert / assume / cover statements.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

TOKEN_RE = re.compile(
    r"""(?P<str>"(?:[^"\\]|\\.)*")
       |(?P<num>\d*'[sS]?[bBoOdDhH][0-9a-fA-F_xXzZ?]+|'[01xXzZ]|\d[\d_]*)
       |(?P<id>[`$]?[A-Za-z_][A-Za-z0-9_$]*)
       |(?P<op>>>>|<<<|===|!==|==|!=|<=|>=|&&|\|\||<<|>>|\*\*|\+:|-:|::|\+\+|--|[-+*/%&|^~!<>=?:;,.@#(){}\[\]'])
    """, re.X)

KEYWORDS = {
    "module", "endmodule", "input", "output", "inout", "logic", "wire", "reg", "int", "bit", "byte", "genvar",
    "parameter", "localparam", "assign", "always", "always_ff", "always_comb", "always_latch", "begin", "end", "if",
    "else", "case", "casez", "casex", "endcase", "default", "for", "generate", "endgenerate", "posedge", "negedge",
    "function", "endfunction", "automatic", "typedef", "enum", "struct", "packed", "import", "unique", "priority",
    "initial", "assert", "assume", "cover", "property", "signed", "unsigned", "return", "or", "and", "not",
}
DECL_KW = {"logic", "wire", "reg", "int", "bit", "byte", "genvar", "parameter", "localparam", "typedef", "import",
           "input", "output", "inout"}
BIN_SWAP = {"+": "-", "-": "+", "&": "|", "|": "&", "^": "|", "==": "!=", "!=": "==", "<": "<=", "<=": "<",
            ">": ">=", ">=": ">", "&&": "||", "||": "&&", "<<": ">>", ">>": "<<", "*": "+"}
RED_SWAP = {"&": "|", "|": "&", "^": "&"}
OPEN = {"(": ")", "[": "]", "{": "}"}
CLOSE = {")", "]", "}"}


@dataclass
class Tok:
    kind: str     # str num id op
    text: str
    start: int
    end: int
    line: int


@dataclass
class Site:
    op: str
    start: int
    end: int
    repl: str
    line: int
    orig: str


def blank_comments(src: str) -> str:
    """Comments replaced by spaces (newlines kept), so offsets and line numbers are unchanged."""
    out = []
    i, n = 0, len(src)
    while i < n:
        if src.startswith("//", i):
            j = src.find("\n", i)
            j = n if j < 0 else j
            out.append(" " * (j - i))
            i = j
        elif src.startswith("/*", i):
            j = src.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append(re.sub(r"[^\n]", " ", src[i:j]))
            i = j
        elif src[i] == '"':
            m = TOKEN_RE.match(src, i)
            j = m.end() if m else i + 1
            out.append(src[i:j])
            i = j
        else:
            out.append(src[i])
            i += 1
    return "".join(out)


def tokenize(src: str) -> list[Tok]:
    clean = blank_comments(src)
    toks = []
    for m in TOKEN_RE.finditer(clean):
        kind = m.lastgroup
        toks.append(Tok(kind, m.group(), m.start(), m.end(), clean.count("\n", 0, m.start()) + 1))
    return toks


def parse_num(t: str):
    """-> (width|None, base, value|None, digits) for a numeric token."""
    m = re.fullmatch(r"(\d*)'([sS]?)([bBoOdDhH])([0-9a-fA-F_xXzZ?]+)", t)
    if m:
        w, _, b, d = m.groups()
        base = {"b": 2, "o": 8, "d": 10, "h": 16}[b.lower()]
        d = d.replace("_", "")
        try:
            return (int(w) if w else None), b, int(d, base), d
        except ValueError:
            return None, b, None, d
    m = re.fullmatch(r"'([01])", t)
    if m:
        return None, "u", int(m.group(1)), m.group(1)
    return None, "", int(t.replace("_", "")), t


def fmt_num(t: str, val: int) -> str | None:
    """Same literal shape as t with a new value (None when it does not fit)."""
    w, b, _, d = parse_num(t)
    if b == "u":
        return "'" + str(val) if val in (0, 1) else None
    if val < 0:
        return None
    if b == "":
        return str(val)
    if w is not None and val >= (1 << w):
        return None
    base = {"b": 2, "o": 8, "d": 10, "h": 16}[b.lower()]
    digs = {2: format(val, "b"), 8: format(val, "o"), 10: str(val), 16: format(val, "x")}[base]
    if b.isupper():
        digs = digs.upper()
    if base != 10 and "_" not in d:
        digs = digs.rjust(len(d), "0")
    m = re.match(r"(\d*'[sS]?[bBoOdDhH])", t)
    return m.group(1) + digs


def find_sites(src: str) -> list[Site]:
    toks = tokenize(src)
    n = len(toks)
    lines = src.split("\n")
    sites: list[Site] = []

    # ---- pass 1: skip flags, assignment classification, depth, statement boundaries
    skip = [False] * n
    kind = [""] * n          # "asg" assignment op, "cmp" comparison <=, "" other ; "bin"/"un" for + - & | ^
    depth = [0] * n          # depth before the token
    stmt_kind = [""] * n     # for tokens of a statement: "assign" "decl" "proc" "" (updated below)
    d = 0
    in_header = False
    stmt_first = True
    stmt_class = ""
    asg_seen = False
    qcount = 0
    for_paren = -1           # depth at which a for( header opened
    pending_for = False
    i = 0
    while i < n:
        t = toks[i]
        depth[i] = d
        txt = t.text
        if txt == "module":
            in_header = True
        if in_header:
            skip[i] = True
            if txt == ";" and d == 0:
                in_header = False
                stmt_first = True
                stmt_class = ""
                asg_seen = False
            if txt in OPEN:
                d += 1
            elif txt in CLOSE:
                d -= 1
            i += 1
            continue
        if "unused_ok" in lines[t.line - 1]:
            skip[i] = True
        if stmt_first and t.kind != "op":
            if txt in ("assign",):
                stmt_class = "assign"
            elif txt in DECL_KW:
                stmt_class = "decl"
            elif txt in ("assert", "assume", "cover", "endmodule", "import", "typedef", "localparam", "parameter"):
                stmt_class = "skipall"
            else:
                stmt_class = "proc"
            stmt_first = False
        elif stmt_first and t.kind == "op" and txt not in (";",):
            stmt_class = "proc"
            stmt_first = False
        stmt_kind[i] = stmt_class
        if (stmt_class == "decl" and not asg_seen) or stmt_class == "skipall":
            skip[i] = True
        if txt == "for":
            pending_for = True
        if txt == "(" and pending_for:
            for_paren = d
            pending_for = False
        if for_paren >= 0:
            skip[i] = True
        if txt in OPEN:
            d += 1
        elif txt in CLOSE:
            d -= 1
            if txt == ")" and for_paren >= 0 and d == for_paren:
                for_paren = -1
                stmt_first = True
                stmt_class = ""
                asg_seen = False
        # classify operators
        if t.kind == "op":
            if txt == "=" and depth[i] == 0 and for_paren < 0:
                kind[i] = "asg"
                asg_seen = True
            elif txt == "<=":
                if depth[i] == 0 and not asg_seen and stmt_class == "proc" and for_paren < 0:
                    kind[i] = "asg"
                    asg_seen = True
                else:
                    kind[i] = "cmp"
            elif txt in ("+", "-", "&", "|", "^"):
                prev = toks[i - 1] if i else None
                is_bin = prev is not None and (prev.kind in ("num", "id") and prev.text not in KEYWORDS or
                                               prev.text in (")", "]", "}"))
                kind[i] = "bin" if is_bin else "un"
            elif txt == "?":
                qcount += 1
            elif txt == ":" and depth[i] == 0:
                if qcount > 0:
                    qcount -= 1
                else:
                    stmt_first = True
                    stmt_class = ""
                    asg_seen = False
            if txt == ";" and depth[i] == 0:
                stmt_first = True
                stmt_class = ""
                asg_seen = False
                qcount = 0
        elif txt in ("begin", "end", "else", "generate", "endgenerate", "endcase", "default") or \
                txt in ("always", "always_ff", "always_comb"):
            if txt in ("begin", "end", "else", "generate", "endgenerate", "endcase"):
                stmt_first = True
                stmt_class = ""
                asg_seen = False
        i += 1

    # ---- helpers
    def match_close(j: int) -> int:
        """index of the token closing the bracket opened at j."""
        dd = 0
        for k in range(j, n):
            if toks[k].text in OPEN:
                dd += 1
            elif toks[k].text in CLOSE:
                dd -= 1
                if dd == 0:
                    return k
        return -1

    def stmt_start2(j: int) -> int:
        """like stmt_start but also stops after a depth-0 `)` that closes an if/for/always header."""
        dd = 0
        k = j - 1
        while k >= 0:
            x = toks[k].text
            if x in CLOSE:
                if dd == 0 and x == ")":
                    return k + 1
                dd += 1
            elif x in OPEN:
                dd -= 1
                if dd < 0:
                    return k + 1
            elif dd == 0 and x in (";", "begin", "end", "else", "endcase", "generate", ":", "default"):
                return k + 1
            k -= 1
        return 0

    def stmt_end(j: int) -> int:
        dd = 0
        for k in range(j, n):
            x = toks[k].text
            if x in OPEN:
                dd += 1
            elif x in CLOSE:
                dd -= 1
                if dd < 0:
                    return k
            elif x == ";" and dd == 0:
                return k
        return n - 1

    def text(a: int, b: int) -> str:   # tokens a..b inclusive
        return src[toks[a].start:toks[b].end]

    def add(op: str, a: int, b: int, repl: str):
        s, e = toks[a].start, toks[b].end
        if src[s:e] == repl:
            return
        sites.append(Site(op, s, e, repl, toks[a].line, src[s:e]))

    # LHS token set (not eligible for use0/use1) and per-assignment info
    lhs = [False] * n
    asg_idx = [i for i in range(n) if kind[i] == "asg"]
    for a in asg_idx:
        for k in range(stmt_start2(a), a):
            lhs[k] = True

    # ---- pass 2: operators
    for i, t in enumerate(toks):
        if skip[i] and not (kind[i] == "asg" and stmt_kind[i] == "decl"):
            continue
        if stmt_kind[i] == "skipall":
            continue
        txt = t.text
        sk = skip[i]
        # binary / unary operator swaps
        if t.kind == "op" and not sk:
            if kind[i] in ("bin", "cmp") or txt in ("==", "!=", "<", ">", ">=", "&&", "||", "<<", ">>", "*"):
                if txt in BIN_SWAP and kind[i] != "un" and kind[i] != "asg":
                    add("binop", i, i, BIN_SWAP[txt])
            if kind[i] == "un" and txt in RED_SWAP:
                add("redswap", i, i, RED_SWAP[txt])
            if txt in ("~", "!"):
                add("notdrop", i, i, "")
        # constants
        if t.kind == "num" and not sk:
            w, b, v, dg = parse_num(txt)
            if v is not None:
                for op, nv in (("const_inc", v + 1), ("const_dec", v - 1)):
                    r = fmt_num(txt, nv)
                    if r is not None:
                        add(op, i, i, r)
                if w is not None and w > 1 and b != "u":
                    r = fmt_num(txt, v ^ (1 << (w - 1)))
                    if r is not None:
                        add("const_flip", i, i, r)
        # rvalue stuck-at of a signal read
        if t.kind == "id" and not sk and not lhs[i] and t.text not in KEYWORDS and not t.text.startswith(("$", "`")):
            prev = toks[i - 1].text if i else ""
            nxt = toks[i + 1].text if i + 1 < n else ""
            if (prev not in (".", "::", "@") and nxt not in ("(", "::") and not re.fullmatch(r"[A-Z][A-Z0-9_]*", t.text)
                    and stmt_kind[i] in ("assign", "proc", "decl")):
                end = i
                if nxt == "[":
                    k = i + 1
                    while k < n and toks[k].text == "[":
                        c = match_close(k)
                        if c < 0:
                            break
                        end = c
                        k = c + 1
                    r0, r1 = "1'b0", "1'b1"
                else:
                    r0, r1 = "1'b0", "1'b1"
                if t.text not in ("posedge", "negedge"):
                    add("use0", i, end, r0)
                    add("use1", i, end, r1)
        # if conditions
        if txt == "if" and not sk and i + 1 < n and toks[i + 1].text == "(":
            c = match_close(i + 1)
            if c > 0:
                inner = src[toks[i + 1].end:toks[c].start]
                s, e = toks[i + 1].end, toks[c].start
                sites.append(Site("cond_neg", s, e, "!(" + inner.strip() + ")", t.line, inner))
                sites.append(Site("cond_true", s, e, "1'b1", t.line, inner))
                sites.append(Site("cond_false", s, e, "1'b0", t.line, inner))
        # ternary
        if txt == "?" and not sk:
            # false arm end and matching colon
            dd, q, colon, end = 0, 0, -1, -1
            for k in range(i + 1, n):
                x = toks[k].text
                if x in OPEN:
                    dd += 1
                elif x in CLOSE:
                    dd -= 1
                    if dd < 0:
                        end = k - 1
                        break
                elif dd == 0 and x == "?":
                    q += 1
                elif dd == 0 and x == ":":
                    if q == 0:
                        colon = k
                        break
                    q -= 1
                elif dd == 0 and x in (";", ","):
                    break
            if colon > 0:
                dd = 0
                for k in range(colon + 1, n):
                    x = toks[k].text
                    if x in OPEN:
                        dd += 1
                    elif x in CLOSE:
                        dd -= 1
                        if dd < 0:
                            end = k - 1
                            break
                    elif dd == 0 and x in (";", ","):
                        end = k - 1
                        break
                # condition start
                dd = 0
                cs = i - 1
                while cs >= 0:
                    x = toks[cs].text
                    if x in CLOSE:
                        dd += 1
                    elif x in OPEN:
                        dd -= 1
                        if dd < 0:
                            break
                    elif dd == 0 and (x in (",", "?", ":", ";", "begin", "assign", "else", "return") or kind[cs] == "asg"
                                      or (x == "=" and kind[cs] == "asg")):
                        break
                    cs -= 1
                cs += 1
                if cs < i and end > colon:
                    true_t = src[toks[i].end:toks[colon].start]
                    false_t = src[toks[colon].end:toks[end].end]
                    s = toks[i].end
                    e = toks[end].end
                    sites.append(Site("tern_swap", s, e, f" ({false_t.strip()}) : ({true_t.strip()})", t.line,
                                      src[s:e]))
                    cond = src[toks[cs].start:toks[i - 1].end]
                    sites.append(Site("tern_neg", toks[cs].start, toks[i - 1].end, f"!({cond})", t.line, cond))
        # assignment-level ops
        if kind[i] == "asg":
            e = stmt_end(i)
            if e > i and toks[e].text == ";":
                rhs_a, rhs_b = i + 1, e - 1
                if rhs_a <= rhs_b:
                    rhs = text(rhs_a, rhs_b)
                    for op, r in (("stuck0", "'0"), ("stuck1", "'1")):
                        if rhs.strip() != r and not re.fullmatch(r"\d*'[bBdDhH]?[01]", rhs.strip()):
                            add(op, rhs_a, rhs_b, r)
                if stmt_kind[i] == "proc":
                    s = stmt_start2(i)
                    if s < i:
                        sites.append(Site("drop", toks[s].start, toks[e].end, ";", toks[s].line,
                                          src[toks[s].start:toks[e].end]))
    return sites


def apply_site(src: str, s: Site) -> str:
    return src[:s.start] + s.repl + src[s.end:]


def site_id(module: str, src: str, s: Site) -> str:
    ctx = re.sub(r"\s+", " ", src[max(0, s.start - 48):s.start])
    h = hashlib.sha1(f"{module}|{s.op}|{ctx}|{s.orig}|{s.repl}".encode()).hexdigest()[:10]
    return f"{module}:{s.op}:{h}"
