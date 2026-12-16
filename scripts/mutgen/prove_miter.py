"""Sequential miter proof for line_tx / line_rx mutants (used by prove.py, method "miter").

The original and the mutant (module renamed) run side by side behind one line_cfg_store (test/lockstep/coder/
cfg_store.sv: the effective config and event pulses, computed exactly as the regmap does) with identical free
inputs. SymbiYosys (abc pdr, unbounded) must prove every compared output equal in every cycle after the reset cycle.
Three levels, tried in order; the first that passes decides the class:
  none     : no assumption                                  -> class equivalent
  port     : + the engine port contract (push fits the 32-bit TX buffer, pop_n <= rx_cnt)
                                                            -> equivalent_under_contract (coder_port_contract)
  dontcare : + the documented don't-cares (dec_bit when dec_valid is 0, buffer bits at or above the count)
                                                            -> equivalent_under_contract (coder_port_contract +
                                                               dont_care_outputs)
A `drop` of a combinational default may infer a latch; slang rejects that, the proof then reports "unproven".
"""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

PORTS_TX = """clk, clear, tick, rebuild, cfg, en, f_en, f_p, f_n, f_rel, ev_rst, ev_dis, ev_en_rise, ev_f_rise,
 ev_f_fall, push_en, push_n, push_data, unf_clr""".replace("\n", "").split(", ")

STORE = """  logic [10:0] tcfg, rcfg, timm, rimm; logic ten, ren, fen, fp, fn, frel, evr, evd, eve, evfr, evff, rxw, rxr, ten_q, ren_q;
  logic [3:0] fimm;
  line_cfg_store u_ls (.clk(clk), .clear(clear), .rebuild(rebuild), .tx_rebuild_cfg(tx_rebuild_cfg),
      .rx_rebuild_cfg(rx_rebuild_cfg), .tx_cfg_we(tx_cfg_we), .tx_cfg_imm(tx_cfg_imm),
      .force_we(force_we), .force_imm(force_imm), .rx_cfg_we(rx_cfg_we), .rx_cfg_imm(rx_cfg_imm),
      .tx_cfg(tcfg), .rx_cfg(rcfg), .tx_en(ten), .rx_en(ren), .f_en(fen), .f_p(fp), .f_n(fn), .f_rel(frel),
      .ev_rst(evr), .ev_dis(evd), .ev_en_rise(eve), .ev_f_rise(evfr), .ev_f_fall(evff), .rx_ev_we(rxw),
      .rx_ev_rst(rxr), .tx_imm(timm), .rx_imm(rimm), .tx_en_q(ten_q), .rx_en_q(ren_q), .force_imm_q(fimm));
  logic init = 1'b1;
  always_ff @(posedge clk) init <= 1'b0;
  always_comb assume (!init || clear);
"""

HEAD = """module mit (input logic clk, clear, rebuild, tick, input logic [10:0] tx_rebuild_cfg, rx_rebuild_cfg,
    input logic tx_cfg_we, input logic [11:0] tx_cfg_imm, input logic force_we, input logic [3:0] force_imm,
    input logic rx_cfg_we, input logic [11:0] rx_cfg_imm,
    input logic push_en, input logic [5:0] push_n, input logic [31:0] push_data, input logic unf_clr,
    input logic pop_en, input logic [5:0] pop_n, input logic p_in, n_in, input logic [2:0] flag_clr);
"""


def miter_src(module: str, level: str, nd: bool = False) -> str:
    L = [HEAD.replace("input logic pop_en", "input logic [63:0] nd, input logic pop_en") if nd else HEAD, STORE]
    if module == "line_tx":
        outs = """logic p, n, oe, tx_empty, fpend, fact, sent, unf, lvl, slot, second, stuff;
  logic [5:0] cnt; logic [31:0] buf_; logic [4:0] ones;"""
        conn = """.clk(clk), .clear(clear), .tick(tick), .rebuild(rebuild), .cfg(tcfg), .en(ten), .f_en(fen), .f_p(fp),
      .f_n(fn), .f_rel(frel), .ev_rst(evr), .ev_dis(evd), .ev_en_rise(eve), .ev_f_rise(evfr), .ev_f_fall(evff),
      .push_en(push_en), .push_n(push_n), .push_data(push_data), .unf_clr(unf_clr),
      .p(P_), .n(N_), .oe_release(OE_), .ltx_cnt(CNT_), .ltx_buf(BUF_), .tx_empty(EM_), .force_pending(FP_),
      .force_active(FA_), .tx_sent(SE_), .line_unf(UN_), .st_level(LV_), .st_ones(ON_), .st_slot(SL_),
      .st_second(S2_), .st_stuff(ST_)"""
        def inst(tag, name):
            c = conn
            for k, v in (("P_", "p"), ("N_", "n"), ("OE_", "oe"), ("CNT_", "cnt"), ("BUF_", "buf"), ("EM_", "em"),
                         ("FP_", "fpe"), ("FA_", "fa"), ("SE_", "se"), ("UN_", "un"), ("LV_", "lv"), ("ON_", "on"),
                         ("SL_", "sl"), ("S2_", "s2"), ("ST_", "st")):
                c = re.sub(rf"\b{k}", v + tag, c)
            return (f"  logic p{tag}, n{tag}, oe{tag}, em{tag}, fpe{tag}, fa{tag}, se{tag}, un{tag}, lv{tag}, sl{tag}, s2{tag}, st{tag};\n"
                    f"  logic [5:0] cnt{tag}; logic [31:0] buf{tag}; logic [4:0] on{tag};\n  {name} u{tag} ({c});\n")
        L += [inst("g", "line_tx_g"), inst("m", "line_tx_m").replace("u" + "m (", "um (.nd_0(nd), ") if nd else inst("m", "line_tx_m")]
        if level != "none":
            L.append("  always_comb if (!clear && !rebuild && push_en) assume ({1'b0, cntg} + {1'b0, push_n} <= 7'd32);\n")
        eq = ("pg == pm && ng == nm && oeg == oem && cntg == cntm && emg == emm && fpeg == fpem && fag == fam && "
              "seg == sem && ung == unm && lvg == lvm && ong == onm && slg == slm && s2g == s2m && stg == stm")
        mask = "((bufg ^ bufm) & ((cntg >= 6'd32) ? 32'hFFFFFFFF : ((32'd1 << cntg[4:0]) - 32'd1))) == 32'd0" \
            if level == "dontcare" else "bufg == bufm"
        L.append(f"  always_comb if (!init) begin assert ({eq}); assert ({mask}); end\n")
    else:
        conn = """.clk(clk), .clear(clear), .tick(tick), .rebuild(rebuild), .cfg(rcfg), .en(ren), .ev_we(rxw), .ev_rst(rxr),
      .pop_en(pop_en), .pop_n(pop_n), .p_in(p_in), .n_in(n_in), .flag_clr(flag_clr),
      .dec_valid(DV_), .dec_bit(DB_), .rx_cnt(CNT_), .rx_buf(BUF_), .both_low(BL_), .flag_line_ovf(FO_),
      .flag_stuff_err(FS_), .flag_line_err(FL_), .st_prev(PV_), .st_ones(ON_), .st_slot(SL_), .st_first(FI_),
      .st_hunting(HU_)"""
        def inst(tag, name):
            c = conn
            for k, v in (("DV_", "dv"), ("DB_", "db"), ("CNT_", "cnt"), ("BUF_", "buf"), ("BL_", "bl"), ("FO_", "fo"),
                         ("FS_", "fs"), ("FL_", "fl"), ("PV_", "pv"), ("ON_", "on"), ("SL_", "sl"), ("FI_", "fi"),
                         ("HU_", "hu")):
                c = re.sub(rf"\b{k}", v + tag, c)
            return (f"  logic dv{tag}, db{tag}, bl{tag}, fo{tag}, fs{tag}, fl{tag}, pv{tag}, sl{tag}, fi{tag}, hu{tag};\n"
                    f"  logic [5:0] cnt{tag}; logic [31:0] buf{tag}; logic [4:0] on{tag};\n  {name} u{tag} ({c});\n")
        L += [inst("g", "line_rx_g"), inst("m", "line_rx_m").replace("um (", "um (.nd_0(nd), ") if nd else inst("m", "line_rx_m")]
        if level != "none":
            L.append("  always_comb if (!clear && !rebuild && pop_en) assume (pop_n <= cntg);\n")
        eq = ("dvg == dvm && cntg == cntm && blg == blm && fog == fom && fsg == fsm && flg == flm && pvg == pvm && "
              "ong == onm && slg == slm && fig == fim && hug == hum")
        db = "(!dvg || dbg == dbm)" if level == "dontcare" else "dbg == dbm"
        mask = "((bufg ^ bufm) & ((cntg >= 6'd32) ? 32'hFFFFFFFF : ((32'd1 << cntg[4:0]) - 32'd1))) == 32'd0" \
            if level == "dontcare" else "bufg == bufm"
        L.append(f"  always_comb if (!init) begin assert ({eq}); assert ({db}); assert ({mask}); end\n")
    L.append("endmodule\n")
    return "".join(L)


def prove_miter(module: str, gold: str, mutant: str, site: tuple | None = None, timeout: int = 900) -> tuple[str, str]:
    """-> (level or 'unproven', detail). `site` = (start, end, repl, orig) of the mutation in the original text."""
    if module not in ("line_tx", "line_rx"):
        return "unproven", "miter only for line_tx/line_rx"
    variants = [("plain", mutant, False)]
    if site:
        start, end, repl, orig = site
        # (a) a constant bit index pushed out of range reads 0 in Verilator (slang rejects it): model it as 1'b0
        mm = re.search(r"(\w+)\[$", mutant[:start + len(repl) - len(repl)] + "")
        pre = mutant[:start]
        mo = re.search(r"(\w+)\[$", pre)
        if mo and mutant[start + len(repl):start + len(repl) + 1] == "]":
            variants.append(("oob0", pre[:mo.start()] + "1'b0" + mutant[start + len(repl) + 1:], False))
        # (b) a dropped combinational statement `lhs = rhs;` leaves a latch (the last value): model the stale value as
        # an arbitrary one (over-approximation, so a proof of the arbitrary-value mutant covers the latch)
        md = re.fullmatch(r"\s*(\w+(?:\[[^\]]*\])?)\s*=\s*[^;]+;", orig)
        if md and repl.strip() == ";":
            lhs = md.group(1)
            txt = mutant[:start] + f"{lhs} = nd_0[$bits({lhs})-1:0];" + mutant[start + len(repl):]
            variants.append(("latch_arbitrary", txt, True))
            # (c) exact simulator semantics of the latch: the variable keeps the value it had at the end of the previous
            # clk (Verilator evaluates once per clk with stable inputs); a flop `hold` captures it every posedge
            base = re.sub(r"\w+\[.*", "", lhs)
            txt = mutant[:start] + f"{lhs} = hold_0[$bits({lhs})-1:0];" + mutant[start + len(repl):]
            txt = re.sub(r"(module \w+\s*#?\(.*?\n\s*\);\n)", r"\1  logic [63:0] hold_0;\n", txt, count=1, flags=re.S)
            txt = txt.replace("endmodule", f"  always_ff @(posedge clk) hold_0 <= 64'({lhs});\nendmodule", 1)
            variants.append(("latch_hold", txt, False))
    d = Path(tempfile.mkdtemp(prefix="miter_"))
    try:
        ren = lambda t, s_: re.sub(rf"\bmodule {module}\b", f"module {module}_{s_}", t, count=1)  # noqa: E731
        (d / "gold.sv").write_text(ren(gold, "g"))
        shutil.copy(ROOT / "test/lockstep/coder/cfg_store.sv", d / "store.sv")
        last = ""
        for vname, vtext, nd in variants:
            t = ren(vtext, "m")
            if nd:
                t = re.sub(rf"(module {module}_m\s*\()", r"\1\n    input logic [63:0] nd_0,", t, count=1)
            (d / "mut.sv").write_text(t)
            for level in ("none", "port", "dontcare"):
                (d / "mit.sv").write_text(miter_src(module, level, nd))
                (d / "mit.sby").write_text(
                    "[options]\nmode prove\n\n[engines]\nabc pdr\n\n[script]\nplugin -i slang\n"
                    "read_slang --top mit gold.sv mut.sv store.sv mit.sv\nprep -top mit\n\n[files]\n"
                    "gold.sv\nmut.sv\nstore.sv\nmit.sv\n")
                try:
                    r = subprocess.run(["sby", "-f", "-d", str(d / f"w_{vname}_{level}"), str(d / "mit.sby")], cwd=d,
                                       capture_output=True, text=True, timeout=timeout)
                    out = r.stdout + r.stderr
                except subprocess.TimeoutExpired:
                    out = "[timeout]"
                if "DONE (PASS" in out:
                    note = {"plain": "", "oob0": " (out-of-range bit select modelled as 1'b0, as Verilator reads it)",
                            "latch_arbitrary": " (dropped combinational default modelled as an arbitrary value)",
                            "latch_hold": " (dropped combinational default modelled as a latch that holds the previous clk's final value, the simulator semantics; not synthesizable as written)"}[vname]
                    return level, f"sby abc pdr miter passed at level '{level}'{note}"
                last = f"{vname}/{level}: " + ("FAIL" if "DONE (FAIL" in out else "tool error " + out[-120:].replace("\n", " "))
                if "DONE (FAIL" not in out:
                    break  # elaboration/tool error: the next level would fail the same way, try the next variant
        return "unproven", f"all variants failed (last: {last})"
    finally:
        shutil.rmtree(d, ignore_errors=True)


# ---------------------------------------------------------------------------------------------- generic miter
def _ports(src: str, module: str):
    """[(dir, width_text, name)] from the ANSI header of `module`."""
    m = re.search(rf"module\s+{module}\b(.*?)\n\s*\);", src, re.S)
    hdr = re.sub(r"//[^\n]*", "", m.group(1))
    hdr = hdr[hdr.index("(", hdr.index(")") if "#(" in hdr else 0) + 1:] if "#(" in hdr else hdr[hdr.index("(") + 1:]
    out, depth, cur, tokens = [], 0, "", []
    for ch in hdr:                       # split the port list on top-level commas (a [N-1:0] width may hold commas/colons)
        depth += ch in "[(" ; depth -= ch in "])"
        if ch == "," and depth == 0:
            tokens.append(cur); cur = ""
        else:
            cur += ch
    tokens.append(cur)
    dirn, w = None, ""
    for t in tokens:
        t = t.strip()
        if not t:
            continue
        m = re.match(r"(?:(input|output)\s+)?(?:(?:logic|wire)\s+)?(\[[^\]]+\])?\s*(\w+)$", t)
        if not m:
            raise ValueError(f"cannot parse port '{t}'")
        if m.group(1):
            dirn, w = m.group(1), m.group(2) or ""
        elif m.group(2):
            w = m.group(2)
        out.append((dirn, w, m.group(3)))
    return out


def prove_generic(module: str, files: list[str], gold_file: str, mutant: str, params: dict,
                  timeout: int = 150) -> tuple[str, str]:
    """Unbounded sequential miter of one module against its mutant, free inputs, all outputs compared every cycle after
    the reset cycle. Level 'none': no assumption. Level 'formal': the original is read with -DFORMAL, so its own
    `assume` lines (contracts of its environment) constrain the shared inputs; the mutant is read without them."""
    gsrc = (ROOT / gold_file).read_text()
    ports = _ports(gsrc, module)
    has_clk = any(p[2] == "clk" for p in ports)
    ins = [p for p in ports if p[0] == "input" and p[2] != "clk"]
    outs = [p for p in ports if p[0] == "output"]
    pdecl = ("#(" + ", ".join(f"parameter int {k} = {v}" for k, v in params.items()) + ") ") if params else ""
    pinst = "#(" + ", ".join(f".{k}({k})" for k in params) + ")" if params else ""
    L = [f"module mit {pdecl}(input logic clk" + "".join(f", input logic {w} {n}" for _, w, n in ins) + ");\n"]
    for tag in ("g", "m"):
        L += [f"  logic {w} {n}_{tag};\n" for _, w, n in outs]
    for tag in ("g", "m"):
        conn = ", ".join([".clk(clk)"] * has_clk + [f".{n}({n})" for _, _, n in ins] + [f".{n}({n}_{tag})" for _, _, n in outs])
        L.append(f"  {module}_{tag} {pinst} u_{tag} ({conn});\n")
    has_clear = any(n == "clear" for _, _, n in ins)
    L.append("  logic init = 1'b1;\n  always_ff @(posedge clk) init <= 1'b0;\n")
    if has_clear:
        L.append("  always_comb assume (!init || clear);\n")
    eq = " && ".join(f"{n}_g == {n}_m" for _, _, n in outs)
    L.append(f"  always_comb if (!init) assert ({eq});\nendmodule\n")
    mit = "".join(L)
    d = Path(tempfile.mkdtemp(prefix="gmiter_"))
    try:
        ren = lambda t, s_: re.sub(rf"\bmodule {module}\b", f"module {module}_{s_}", t, count=1)  # noqa: E731
        (d / "mut.sv").write_text(ren(mutant, "m"))
        (d / "mit.sv").write_text(mit)
        others = [f for f in files if f != gold_file]
        last = ""
        for lvl, defs in (("none", ""), ("formal", "-D FORMAL ")):
            (d / "gold.sv").write_text(ren(gsrc, "g"))
            gp = " ".join(f"-G {k}={v}" for k, v in params.items())
            fl = [str(ROOT / f) for f in others]
            rd = f"read_slang --top mit {gp} " + " ".join(["gold.sv", "mut.sv", "mit.sv"] + fl)
            # the FORMAL define must apply to the original only: preprocess it out of the mutant by reading the
            # mutant text with its `ifdef FORMAL blocks removed (mutant carries no assumes/asserts of its own)
            mt = (d / "mut.sv").read_text()
            mt = re.sub(r"`ifdef FORMAL.*?`endif", "", mt, flags=re.S)
            (d / "mut.sv").write_text(mt)
            if lvl == "none":
                gt = re.sub(r"`ifdef FORMAL.*?`endif", "", ren(gsrc, "g"), flags=re.S)
                (d / "gold.sv").write_text(gt)
            else:
                # the original's FORMAL block states its environment contract (assume) and its reachability invariants
                # (assert, proven by the original's own formal task, e.g. formal/dmem_room.sby): both become assumptions
                (d / "gold.sv").write_text(re.sub(r"\bassert\s*\(", "assume (", ren(gsrc, "g")))
                rd = rd.replace("read_slang", "read_slang -D FORMAL", 1)
            (d / "mit.sby").write_text("[options]\nmode prove\n\n[engines]\nabc pdr\n\n[script]\nplugin -i slang\n" +
                                      rd + "\nprep -top mit\nflatten\nmemory_map\ntechmap\nopt -fast\nsetundef -anyseq -undriven\nsetundef -init -zero\nsetundef -anyseq\nsetundef -zero\nopt_clean\n\n[files]\ngold.sv\nmut.sv\nmit.sv\n")
            try:
                r = subprocess.run(["sby", "-f", "-d", str(d / f"w_{lvl}"), str(d / "mit.sby")], cwd=d,
                                   capture_output=True, text=True, timeout=timeout)
                out = r.stdout + r.stderr
            except subprocess.TimeoutExpired:
                out = "[timeout]"
            if "DONE (PASS" in out:
                return lvl, f"sby abc pdr generic miter passed at level '{lvl}'"
            res = "FAIL" if "DONE (FAIL" in out else "error " + "; ".join(l.split("] ",1)[-1] for l in out.splitlines() if "ERROR" in l)[:200]
            last = (last if "last" in dir() else "") + f" [{lvl}: {res}]"
        return "unproven", last
    finally:
        shutil.rmtree(d, ignore_errors=True)
