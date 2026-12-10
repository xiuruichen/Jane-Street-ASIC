# FP2 spike: hard placement blockages (cells may not be placed there).
# --region x0,y0,x1,y1 (um, repeatable). Used to keep standard cells out of the dead-end sliver right of the macro
# column and out of the narrow back-to-back gap between two macros: nets from there must cross macros on a layer
# (Metal3) that the macro blocks completely.
import click
import odb
from reader import click_odb


@click.command()
@click.option("--region", "regions", multiple=True, help="x0,y0,x1,y1 in um")
@click_odb
def main(reader, regions):
    block = reader.block
    dbu = block.getDefUnits()
    for r in regions:
        x0, y0, x1, y1 = [int(round(float(v) * dbu)) for v in r.split(",")]
        b = odb.dbBlockage_create(block, x0, y0, x1, y1)
        b.setSoft(False)
        print(f"[INFO] placement blockage {r} um")


if __name__ == "__main__":
    main()
