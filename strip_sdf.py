import re, sys
# Drop what iverilog cannot annotate: INTERCONNECT lines (needs -ginterconnect, which crashes cocotb's vpi scan) and
# the CELL blocks of the SRAM macros (instance names with a dot, `core.imem0`; the macros use behavioural models).
src, dst = sys.argv[1], sys.argv[2]
lines = open(src).read().split("\n")
out, i, dropped_ic, dropped_cells = [], 0, 0, 0
while i < len(lines):
    l = lines[i]
    if "(INTERCONNECT" in l:
        dropped_ic += 1; i += 1; continue
    if l.strip().startswith("(CELL") and i + 2 < len(lines):
        # a CELL block: CELLTYPE and INSTANCE lines follow; read to the balanced end
        depth, j, blk = 0, i, []
        while True:
            blk.append(lines[j]); depth += lines[j].count("(") - lines[j].count(")")
            j += 1
            if depth <= 0 or j >= len(lines): break
        txt = "\n".join(blk)
        if re.search(r'\(INSTANCE\s+[^)]*\.[^)]*\)', txt) or "RM_IHPSG13" in txt:
            dropped_cells += 1; i = j; continue
        kept = [b for b in blk if "(INTERCONNECT" not in b]
        dropped_ic += len(blk) - len(kept)
        out.extend(kept); i = j; continue
    out.append(l); i += 1
open(dst, "w").write("\n".join(out))
print(f"dropped {dropped_ic} INTERCONNECT lines and {dropped_cells} macro/dotted CELL blocks; kept {len(out)} lines")
