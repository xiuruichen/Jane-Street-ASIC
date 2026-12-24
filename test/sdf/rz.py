import sys,io,zipfile,urllib.request,re,os
url=open(sys.argv[1]).read().strip()
class R(io.RawIOBase):
    def __init__(s):
        r=urllib.request.urlopen(urllib.request.Request(url,headers={'Range':'bytes=0-0'})); s.n=int(r.headers['Content-Range'].split('/')[1]); s.p=0
    def seekable(s): return True
    def readable(s): return True
    def seek(s,o,w=0): s.p=o if w==0 else (s.p+o if w==1 else s.n+o); return s.p
    def tell(s): return s.p
    def readinto(s,b):
        e=min(s.p+len(b),s.n)
        if e<=s.p: return 0
        d=urllib.request.urlopen(urllib.request.Request(url,headers={'Range':f'bytes={s.p}-{e-1}'})).read(); b[:len(d)]=d; s.p+=len(d); return len(d)
z=zipfile.ZipFile(io.BufferedReader(R(),1<<22))
if len(sys.argv)<3:
    for i in z.infolist():
        if re.search(r'final/(sdf|spef|nl|pnl|sdc|metrics)|stapostpnr/.*(max|min|checks|summary)',i.filename): print(i.file_size,i.filename)
else:
    os.makedirs(sys.argv[3],exist_ok=True)
    for i in z.infolist():
        if re.search(sys.argv[2],i.filename):
            o=re.sub(r'.*runs/wokwi/','',i.filename).replace('/','__'); open(os.path.join(sys.argv[3],o),'wb').write(z.read(i)); print(o,i.file_size)
