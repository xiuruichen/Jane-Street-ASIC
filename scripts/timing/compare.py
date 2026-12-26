"""Compares recorded pin events (``pin_record.py``) with the static bounds.

    python scripts/timing/compare.py REC.json... [--json OUT] [--shift N] [-j N]

Every recorded gap must lie inside the static bounds of its pair of instructions, every pair and every event must exist in
the static graph, and no pin may change without an event. ``--shift N`` moves each finite static bound by N clks towards the
inside; the comparison must then fail (a check of the check). Exit status 1 when anything is outside.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

import pinmodel  # noqa: I001  (puts sw/ on the path)
from gaps import adjacency, analyse
from lyrebird.coder import CoderConfig, Enc
from lyrebird.crc import CrcConfig
from lyrebird.engine import EngineConfig
from lyrebird.isa import MovReg, Op, OutDst
from pinmodel import EARLY, Explorer, decode_word


def config(d: dict) -> EngineConfig:
    d = dict(d)
    for k in ("coder_tx", "coder_rx"):
        d[k] = CoderConfig(**{**d[k], "enc": Enc(d[k]["enc"])})
    for k in ("crc_a", "crc_b"):
        d[k] = CrcConfig(**d[k])
    return EngineConfig(**d)


def reachable(words: list[int], cfg: EngineConfig) -> list[int]:
    """The program memory with every word that no path from address 0 can reach set to 0."""
    seen, todo = set(), [0]
    while todo:
        pc = todo.pop() % 256
        if pc in seen:
            continue
        seen.add(pc)
        i = decode_word(words[pc])
        a = i.args
        if i.op == Op.OUT and a["dst"] == OutDst.PC or i.op == Op.MOV and a["dst"] == MovReg.PC:
            return list(words)
        if i.op == Op.JTAB:
            todo += [a["base"] + k for k in range(1 << (a["width"] or 8))]
            continue
        todo.append(cfg.wrap_bottom if cfg.wrap_en and pc == cfg.wrap_top else pc + 1)
        if i.op == Op.JMP:
            todo.append(a["target"])
        if i.op == Op.WAIT and a["timeout_en"]:
            todo.append(a["alt"])
    return [w if k in seen else 0 for k, w in enumerate(words)]


def merge(recs: list[dict]) -> dict:
    """Epochs with the same reachable program, configuration and start modes put together."""
    out: dict = {}
    for rec in recs:
        for ep in rec["epochs"]:
            # Some tests fill the memory behind a program with random words. A word there that never ran counts as 0, as in
            # the table; a word that did run stays.
            ran = set(ep["pcs"])
            words = [w if k < ep["end"] or k in ran else 0 for k, w in enumerate(ep["words"])]
            words = reachable(words, config(ep["cfg"]))
            key = json.dumps([words, ep["cfg"], ep["start"]])
            t = out.setdefault(key, dict(name=ep["name"], words=words, cfg=ep["cfg"], start=ep["start"], gaps={}, tails={},
                                         sites={}, stats=Counter(), problems=set()))
            t["name"] = t["name"] or ep["name"]
            for f in ("gaps", "tails"):
                for *k, n, lo, hi in ep[f]:
                    r = t[f].setdefault(tuple(k), [0, lo, hi])
                    r[0], r[1], r[2] = r[0] + n, min(r[1], lo), max(r[2], hi)
            for lab, m in ep["sites"]:
                t["sites"][lab] = t["sites"].get(lab, 0) | m
            t["stats"].update(ep["stats"])
            t["problems"].update(ep["problems"])
    return out


def check(job) -> dict:
    ep, shift, caps = job
    if caps:
        pinmodel.PC_CAP, pinmodel.TMR_CAP, pinmodel.TOTAL_CAP = caps
    res = dict(name=ep["name"], n=Counter(), bad=[], unhandled=[], pairs=Counter())
    st = ep["start"]
    start = None if st is None else (st[0], tuple(st[1]), tuple(st[2]), *st[3:])
    ex = Explorer(ep["words"], config(ep["cfg"]), start).run()
    n, bad, pairs = res["n"], res["bad"], res["pairs"]
    bad += sorted(ep["problems"])
    if ep["stats"].get("grid", 0) > (4 if ex.slack else 0):
        bad.append(f"{ep['stats']['grid']} ticks off the divider grid")
    n["pin changes"] += ep["stats"].get("pin changes", 0)
    n["line changes"] += ep["stats"].get("line changes", 0)
    if ex.unhandled:
        res["unhandled"] = ex.unhandled
        n["gaps not compared"] += sum(v[0] for k, v in ep["gaps"].items() if k[0] == 16)
        return res
    out = adjacency(ex)
    sites: dict[int, int] = {}
    for e in ex.edges:
        sites[e.label] = sites.get(e.label, 0) | e.must | e.may
    for lab, m in ep["sites"].items():
        if m & ~sites.get(int(lab), 0):
            bad.append(f"event of instruction {int(lab) % EARLY} on pins {m & ~sites.get(int(lab), 0):#06x} not in the graph")
    by_pin: dict[int, list] = {}
    for f in ("gaps", "tails"):
        for k, v in ep[f].items():
            by_pin.setdefault(k[0], []).append((f, k, v))
    for pin, items in sorted(by_pin.items()):
        r = analyse(ex, 0xFFFF if pin == 16 else 1 << pin, out)
        what = "any pin" if pin == 16 else f"P{pin}"
        for f, (_, a, b, flag), (cnt, lo, hi) in items:
            kind = "tail" if f == "tails" else "calm" if flag else "full"
            for view in (("tail",) if f == "tails" else ("calm", "full") if flag else ("full",)):
                bound = getattr(r, view).get((a, b))
                if bound is None:
                    bad.append(f"{what}: {view} {a} to {b} seen ({lo} to {hi} clks) but not in the graph")
                    continue
                slo, shi = bound.clks(r.slack)
                if view == "tail" and flag:
                    shi = None          # a RESYNC edge came later: only the minimum applies
                if shift:
                    slo, shi = slo + shift, None if shi is None else shi - shift
                if lo < slo or shi is not None and hi > shi:
                    bad.append(f"{what}: {view} {a} to {b} seen {lo} to {hi} clks, static {slo} to {shi}")
                if view == kind:
                    grp = ("tail" if f == "tails" else "gap") + (" any" if pin == 16 else " pin")
                    n[grp] += cnt
                    n[grp + (" with a maximum" if shi is not None else " minimum only")] += cnt
                    pairs[grp] += 1
                    pairs[grp + " min reached"] += lo == slo
                    if shi is not None:
                        pairs[grp + " finite"] += 1
                        pairs[grp + " max reached"] += hi == shi
                        pairs[grp + " exact"] += slo == shi
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--json")
    ap.add_argument("--shift", type=int, default=0)
    ap.add_argument("--caps", type=lambda s: tuple(int(x) for x in s.split(",")), metavar="PC,TMR,TOTAL",
                    help="limits of the state exploration (pinmodel.PC_CAP, TMR_CAP, TOTAL_CAP)")
    ap.add_argument("-j", type=int, default=1)
    a = ap.parse_args()
    recs = [json.load(open(f, encoding="utf-8")) for f in a.files]
    total = Counter()
    for r in recs:
        total.update(r["total"])
    eps = list(merge(recs).values())
    jobs = [(e, a.shift, a.caps) for e in eps]
    with ProcessPoolExecutor(a.j) as pool:
        results = list(pool.map(check, jobs)) if a.j > 1 else [check(j) for j in jobs]
    n, pairs, names, nbad = Counter(), Counter(), Counter(), 0
    for r in results:
        n.update(r["n"])
        pairs.update(r["pairs"])
        names[r["name"] or "(not a firmware file)"] += r["n"]["gap any"]
        nbad += len(r["bad"])
        for b in r["bad"][:6]:
            print(f"OUTSIDE {r['name']}: {b}")
        for u in r["unhandled"]:
            print(f"NOT HANDLED {r['name']}: {u}")
    summary = dict(engine_ticks=total["ticks"], ticks_not_analysed=total["ticks outside"], epochs=len(eps),
                   programs=len([k for k in names if k != "(not a firmware file)"]), violations=nbad,
                   counts=dict(sorted(n.items())), pairs=dict(sorted(pairs.items())), gaps_by_program=dict(sorted(names.items())))
    print(json.dumps({k: v for k, v in summary.items() if k != "gaps_by_program"}, indent=1))
    if a.json:
        with open(a.json, "w", encoding="utf-8", newline="\n") as f:
            json.dump(summary, f, indent=1)
            f.write("\n")
    return 1 if nbad else 0


if __name__ == "__main__":
    sys.exit(main())
