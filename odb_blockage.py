# FP2/FP3 spike: hard placement blockages (cells may not be placed there) and placement regions.
# --region x0,y0,x1,y1 (um, repeatable): placement blockage. Used to keep standard cells out of dead-end slivers
# and narrow gaps between macros: nets from there must cross macros on a layer (Metal3) that the macro blocks.
# --fence "prefix:x0,y0,x1,y1" (um, repeatable): ODB placement region (fence) for every instance whose name starts
# with prefix (FP3: places an engine's logic next to its IMEM; needs the engine hierarchy kept in synthesis).
import click
import odb
from reader import click_odb


@click.command()
@click.option("--region", "regions", multiple=True, help="x0,y0,x1,y1 in um")
@click.option("--fence", "fences", multiple=True, help="prefix:x0,y0,x1,y1 in um")
@click_odb
def main(reader, regions, fences):
    block = reader.block
    dbu = block.getDefUnits()
    for r in regions:
        x0, y0, x1, y1 = [int(round(float(v) * dbu)) for v in r.split(",")]
        odb.dbBlockage_create(block, x0, y0, x1, y1)
        print(f"[INFO] placement blockage {r} um")
    for k, f in enumerate(fences):
        prefix, box = f.rsplit(":", 1)
        x0, y0, x1, y1 = [int(round(float(v) * dbu)) for v in box.split(",")]
        reg = odb.dbRegion_create(block, f"fence{k}")
        odb.dbBox_create(reg, x0, y0, x1, y1)
        reg.setRegionType(odb.dbRegionType.INCLUSIVE) if hasattr(odb, "dbRegionType") else None
        grp = odb.dbGroup_create(block, f"grp{k}")
        reg.addGroup(grp)
        n = 0
        for inst in block.getInsts():
            if inst.getName().replace("\\", "").startswith(prefix) and not inst.isFixed() and not inst.isBlock():
                grp.addInst(inst)
                n += 1
        print(f"[INFO] fence{k} {box} um prefix '{prefix}': {n} instances")


if __name__ == "__main__":
    main()
