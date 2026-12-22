"""Write the power grid of a layout database to grid.json. Run: openroad -exit -python extract.py
Reads final.odb from the current directory."""
import json

import odb


def boxes(inst, bx):
    p = [odb.Point(bx.xMin(), bx.yMin()), odb.Point(bx.xMax(), bx.yMax())]
    for q in p:
        inst.getTransform().apply(q)
    x = sorted(q.getX() for q in p); y = sorted(q.getY() for q in p)
    return [x[0], y[0], x[1], y[1]]


db = odb.dbDatabase.create(); odb.read_db(db, "final.odb")
b = db.getChip().getBlock()
res = {la.getName(): la.getResistance() for la in db.getTech().getLayers() if la.getResistance()}
out = {"u": b.getDbUnitsPerMicron(), "res": res, "shapes": [], "vias": [], "insts": [], "macros": []}
for n in b.getNets():
    if n.getSigType() not in ("POWER", "GROUND"):
        continue
    for sw in n.getSWires():
        for w in sw.getWires():
            if w.isVia():
                v = w.getBlockVia() or w.getTechVia(); x, y = w.getViaXY()
                cuts = sum(bx.getTechLayer().getType() == "CUT" for bx in v.getBoxes())
                out["vias"].append([n.getName(), v.getBottomLayer().getName(), v.getTopLayer().getName(), x, y, cuts, v.getName()])
            else:
                out["shapes"].append([n.getName(), w.getTechLayer().getName(), w.xMin(), w.yMin(), w.xMax(), w.yMax(), str(w.getWireShapeType())])
for i in b.getInsts():
    bb = i.getBBox(); m = i.getMaster()
    if m.isBlock():
        pins = [[it.getMTerm().getName(), it.getNet().getName() if it.getNet() else None, bx.getTechLayer().getName(), *boxes(i, bx)]
                for it in i.getITerms() if it.getSigType() in ("POWER", "GROUND")
                for g in it.getMTerm().getMPins() for bx in g.getGeometry()]
        out["macros"].append({"name": i.getName(), "pins": pins})
    else:
        out["insts"].append([i.getName(), m.getName(), bb.xMin(), bb.yMin(), bb.xMax(), bb.yMax()])
json.dump(out, open("grid.json", "w"))
print("grid.json:", {k: len(v) for k, v in out.items() if k not in ("u", "res")}, "ohm per square or per cut:", res)
