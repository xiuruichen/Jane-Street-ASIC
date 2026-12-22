#!/usr/bin/env python3
"""Area budget check on a yosys hierarchical `stat -json` file (abc -liberty typ).

Budgets (docs/superpowers/plans/2026-12-10-phase2-rtl.md, Global Constraints):
  - module `engine`, hierarchical area per instance: <= 145200 um2 at N=2 (the binding check); the H6 harden
    (four engine-sized blocks routed clean at 524k um2 post-route, synthesis to post-route about 1.31x) sets the
    synthesis thresholds that keep more engines open: <= 110000 um2 keeps N=3 open, <= 84000 um2 keeps N=4 open.
    These two are reported every run; `--n 3` / `--n 4` make them binding.
  - shared logic (spi_target, regmap, dmem_tdm, pinmux, sync2, crossbar), summed: <= 103000 um2 (ratchet, was 60000 before R6a)
A module whose hierarchy has no cells (empty shell) is skipped, not failed.
Measured sub-block areas (yosys abc, typ lib; R3 fix round 1; docs/research/spike-results.md): shifter W=32 8,197 um2,
rot16 (IN PINS rotator, allowed by the review ruling, instantiated since R4) 1,219 um2: budgeted inside the engine
limit above, not separately.
R4 (docs/research/spike-results.md "R4"): engine 86,708 um2 (R3: 61,567; R4 adds 25.1k: two FIFOs of depth 2 at
5,354 each, Kogge-Stone ALU adder 1,832, rot16 1,219 and about 8.6k of IN/OUT/PUSH/PULL/IRQ control and muxes).
Projection of the full engine (R4 + CRC + line coder of Phase 3, about 31k to 35k more): about 118k to 122k, so N=2
fits (130k then) and the N=3 threshold (110k) is exceeded unless the FIFOs or the coder shrink.
Two synthesis recipes exist: the default `scripts/rtl_synth.sh` (yosys `synth` then plain `abc -liberty`) is what
the budget above is written against; `ABC_STRATEGY=area0 scripts/rtl_synth.sh` maps with the LibreLane default
strategy ("AREA 0" abc script of librelane/scripts/pyosys/construct_abc_script.py, D = clock period) and the CI
prints both numbers for the engine; run this script on either JSON.
Exit status 1 when a checked budget is exceeded.
"""
from __future__ import annotations

import argparse
import json
import re
import sys

# Rebaselined 2026-12-22 from the 130,000 um2 planning estimate. The full chip closes with this engine (tag v2-closes, CI
# run 50986491465: slow setup +1.105 ns at 16.67 ns, DRT 0, LVS clean), which was the agreed way to settle the limit.
# Measured there: 144,919 um2 with plain abc, 138,187 um2 with AREA 0. The limit is the larger value + 300, so it is a
# ratchet like SHARED_LIMIT. The N=3 and N=4 values are unchanged.
ENGINE_LIMIT = {2: 145_200.0, 3: 110_000.0, 4: 84_000.0}
SHARED_MODULES = ("host_if", "spi_target", "regmap", "dmem_tdm", "pinmux", "sync2", "crossbar")
# Rebaselined 2026-12-11 to the measured 101,746 um2 (SPI/regmap grew after R6a), rounded up: this is now a ratchet so
# shared area cannot grow silently. Engine count decision pending synth-only census (Dec 11); lower it when that lands.
# 2026-12-15: registered host register write (docs/host.md). Measured over the base: plain abc 87,051 (+750), AREA 0 abc
# 87,936 (+3,052: 43 registered host_regs flops at about 2.1k, 8 engine-side flops and the extra select logic). The limit
# is the larger measured value + 300 (the AREA 0 run is gated too). The change flags are registered rather than
# recomputed from the registered data, which removed 2.3k of duplicated compare logic per engine.
SHARED_LIMIT = 88_240.0


def base_name(raw: str) -> str:
    """'\\engine' -> 'engine'; '$paramod$h\\fifo\\DEPTH=2' -> 'fifo'."""
    parts = [p for p in re.split(r"\\", raw) if p]
    parts = [p for p in parts if not p.startswith("$") and "=" not in p]
    return parts[-1] if parts else raw


def load(path: str) -> dict[str, dict]:
    """name -> {area (hier. total), own, cells (hier. total cells), kids {name: count}}."""
    mods = json.load(open(path))["modules"]
    info: dict[str, dict] = {}
    for raw, m in mods.items():
        info[base_name(raw)] = {"area": float(m.get("area", 0)), "cells": int(m.get("num_cells", 0)),
                                "by_type": m.get("num_cells_by_type", {})}
    for i in info.values():
        # submodule instances appear in num_cells_by_type under the module's own name
        i["kids"] = {base_name(k): v for k, v in i.pop("by_type").items() if base_name(k) in info}
    for n, i in info.items():
        i["own"] = i["area"] - sum(info[k]["area"] * c for k, c in i["kids"].items() if k in info)
    return info


def hier_cells(info: dict[str, dict], name: str) -> int:
    i = info[name]
    return i["cells"] + sum(hier_cells(info, k) * c for k, c in i["kids"].items() if k in info)


def check(info: dict[str, dict], n: int) -> int:
    rc = 0
    if "engine" not in info or hier_cells(info, "engine") <= 6:
        print("area_budget: engine is an empty shell, skipping engine budget")
    else:
        a, lim = info["engine"]["area"], ENGINE_LIMIT[n]
        ok = a <= lim
        print(f"area_budget: engine {a:,.0f} um2 (limit {lim:,.0f} at N={n}) {'ok' if ok else 'OVER BUDGET'}")
        for k in (3, 4):
            print(f"area_budget:   keeps N={k} open (<= {ENGINE_LIMIT[k]:,.0f}): "
                  f"{'yes' if a <= ENGINE_LIMIT[k] else 'no'} ({ENGINE_LIMIT[k] - a:+,.0f} um2 headroom)")
        rc |= not ok
    shared, seen = 0.0, False
    for m in SHARED_MODULES:
        if m in info and hier_cells(info, m) > 6:
            top_count = sum(i["kids"].get(m, 0) for i in info.values()) or 1
            shared += info[m]["area"] * top_count
            seen = True
    if not seen:
        print("area_budget: shared modules are empty shells, skipping shared budget")
    else:
        ok = shared <= SHARED_LIMIT
        print(f"area_budget: shared {shared:,.0f} um2 (limit {SHARED_LIMIT:,.0f}) {'ok' if ok else 'OVER BUDGET'}")
        rc |= not ok
    return int(rc)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("json")
    ap.add_argument("--n", type=int, choices=sorted(ENGINE_LIMIT), default=2, help="engine count (default 2)")
    a = ap.parse_args()
    return check(load(a.json), a.n)


if __name__ == "__main__":
    sys.exit(main())
