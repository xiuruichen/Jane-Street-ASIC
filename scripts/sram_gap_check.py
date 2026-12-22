"""List the Metal4 between the VDD! and VDDARRAY! pins of SRAM macros (needs klayout): sram_gap_check.py <gds> <lef> [...]"""
import klayout.db as k,sys,re
for g,lef in zip(sys.argv[1::2],sys.argv[2::2]):
    l=k.Layout(); l.read(g); t=l.top_cell(); print(t.name,"dbu",l.dbu)
    T=open(lef).read(); W,H=map(float,re.search(r"SIZE\s+([\d.]+) BY ([\d.]+)",T).groups())
    m4=k.Region()
    for i in l.layer_indexes():
        n=l.get_info(i)
        if n.layer==50 and n.datatype==0: m4=k.Region(t.begin_shapes_rec(i)); print("Metal4 50/0 found")
    m4.merge()
    def pin(p):
        s=re.search(r"PIN %s\s.*?END %s"%(re.escape(p),re.escape(p)),T,re.S)[0]; L=None; o=[]
        for x in s.split("\n"):
            m=re.match(r"\s*LAYER\s+(\S+)",x); L=m[1] if m else L
            m=re.match(r"\s*RECT\s+([-\d.]+) ([-\d.]+) ([-\d.]+) ([-\d.]+)",x)
            if m and L=="Metal4": o.append(tuple(map(float,m.groups())))
        return o
    a=pin("VDD!"); b=pin("VDDARRAY!"); vs=pin("VSS!"); d=l.dbu
    y0=max(r[3] for r in a if r[3]<H-1)+0.01; y1=min(r[1] for r in b)-0.01; print("gap y",y0,y1,"H",H)
    n=0;f=0;ex=[]
    for r in b:
        box=k.Region(k.DBox(r[0],y0,r[2],y1).to_itype(d)); x=m4&box; n+=1
        if not x.is_empty(): f+=1; ex.append(str(x.bbox().to_dtype(d)))
    print("columns",n,"with metal in gap",f,ex[:3])
    # which polygons is that metal part of
    allp=k.Region(k.DBox(0,y0,W,y1).to_itype(d))&m4; print("all M4 in gap",allp.count(),"polys, area um2",round(allp.area()*d*d,1))
    vr=k.Region(); [vr.insert(k.DBox(*r).to_itype(d)) for r in vs]
    print("after removing VSS pins:",(allp-vr).count(), [str(p.bbox().to_dtype(d)) for p in list((allp-vr).each())[:5]])

    full=k.Region(); [full.insert(k.DBox(*r).to_itype(d)) for r in a+vs if r[3]>H-1]
    rest=allp-full; print("foreign metal in gap beyond full-height VDD!/VSS! columns:",rest.count(),[str(q.bbox().to_dtype(d)) for q in list(rest.each())[:5]])
