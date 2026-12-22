"""Check that each SRAM power pin gets a Metal4 stripe of the right net: pdn_check.py <final.def> <sram lef dir>"""
import re,sys,collections
de=open(sys.argv[1],errors="replace").read(); libdir=sys.argv[2]
u=int(re.search(r"UNITS DISTANCE MICRONS (\d+)",de)[1])
mac=[(m[1],m[2],int(m[3])/u,int(m[4])/u,m[5]) for m in re.finditer(r"- (core\.(?:imem0|imem1|dmem)) (\S+).*?(?:FIXED|PLACED) \( (\d+) (\d+) \) (\w+)",de,re.S)]
sn=de[de.index("SPECIALNETS"):de.index("END SPECIALNETS")]
st=[]
for net in("VPWR","VGND"):
    b=re.search(r"- %s \(.*?;\n"%net,sn,re.S)[0]
    for m in re.finditer(r"(?:ROUTED|NEW) Metal4 (\d+) \+ SHAPE (\w+) \( (\d+) (\d+)(?: \d+)? \) \( (\S+) (\S+)(?: \d+)? \)",b):
        w,x,y=int(m[1])/u,int(m[3])/u,int(m[4])/u;x2=x if m[5]=="*" else int(m[5])/u;y2=y if m[6]=="*" else int(m[6])/u
        st.append((net,x-w/2,min(y,y2),x+w/2,max(y,y2)) if x==x2 else (net,min(x,x2),y-w/2,max(x,x2),y+w/2))
print("Metal4 PDN shapes",len(st))
exp={"VDD!":"VPWR","VDDARRAY!":"VPWR","VSS!":"VGND"}
for inst,ty,X,Y,o in mac:
    lef=open(f"{libdir}/{ty}.lef").read(); W,H=map(float,re.search(r"SIZE\s+([\d.]+) BY ([\d.]+)",lef).groups())
    def tr(r):
        a,b,c,d=r
        if o in("FS","MX"): b,d=H-d,H-b
        elif o!="N": raise SystemExit(o)
        return X+a,Y+b,X+c,Y+d
    def rects(t):
        L=None;out=[]
        for l in t.split("\n"):
            m=re.match(r"\s*LAYER\s+(\S+)",l); L=m[1] if m else L
            m=re.match(r"\s*RECT\s+([-\d.]+) ([-\d.]+) ([-\d.]+) ([-\d.]+)",l)
            if m: out.append((L,tr(tuple(map(float,m.groups())))))
        return out
    for pin,net in exp.items():
        rs=[r for L,r in rects(re.search(r"PIN %s\s.*?END %s"%(re.escape(pin),re.escape(pin)),lef,re.S)[0]) if L=="Metal4"]
        hit=0;bad=0;nohit=[];ws=[]
        for r in rs:
            same=False
            for n,a,b,c,d in st:
                ox=min(r[2],c)-max(r[0],a); oy=min(r[3],d)-max(r[1],b)
                if ox>0.001 and oy>0.001:
                    if n==net: same=True; ws.append(round(ox,2))
                    else: bad+=1
            hit+=same
            if not same: nohit.append(tuple(round(v,1) for v in r))
        print(inst,pin,"shapes",len(rs),"on",net,hit,"wrong-net overlaps",bad,"overlap widths",dict(collections.Counter(ws)),"unhit e.g.",nohit[:3])
    obs=[r for L,r in rects(lef[lef.rindex("\n  OBS"):]) if L=="Metal4"]
    print("   OBS M4 rects",len(obs),"stripe overlaps",sum(1 for r in obs for n,a,b,c,d in st if min(r[2],c)-max(r[0],a)>.001 and min(r[3],d)-max(r[1],b)>.001))
