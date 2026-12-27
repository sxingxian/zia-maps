import collections, sys, osmium
from osmium.geom import WKBFactory
import shapely
W = WKBFactory(); keys = ("layer","level","location","tunnel","covered","indoor","building","building:part","building:levels","building:min_level","min_level","max_level","building:levels:underground","height","min_height","railway","public_transport","station","name","subway","operator")
rows=[]
class H(osmium.SimpleHandler):
    def area(self,a):
        t=a.tags
        if not (t.get("building","no")!="no" or t.get("building:part","no")!="no"): return
        d={k:t.get(k) for k in keys if k in t}
        try: g=shapely.from_wkb(W.create_multipolygon(a)); c=g.centroid; m=round(g.area*111320**2)
        except Exception: return
        rows.append((a.orig_id(),c.x,c.y,m,d,dict((x.k,x.v) for x in t)))
H().apply_file(sys.argv[1],locations=True)
neg=lambda v:(v or "").strip().startswith("-")
print("all",len(rows))
why={"layer<0":lambda d:neg(d.get("layer")),"location":lambda d:"location" in d,"level<0":lambda d:neg(d.get("level")),"tunnel":lambda d:"tunnel" in d,"levels 0":lambda d:d.get("building:levels")=="0","underground levels only":lambda d:"building:levels:underground" in d and "building:levels" not in d}
for n,f in why.items():
    s=[r for r in rows if f(r[4])]
    print("==",n,len(s),collections.Counter((r[4].get("building"),r[4].get("location"),r[4].get("layer")) for r in s).most_common(14))
    for r in sorted(s,key=lambda r:-r[3])[:12]: print("  ",r[0],round(r[1],5),round(r[2],5),r[3],r[4])
st=[r for r in rows if r[4].get("building") in("train_station","station","subway_entrance","transportation") or "railway" in r[4] or "station" in r[4] or r[4].get("public_transport")]
print("== stations",len(st)); 
for r in st[:250 if len(rows)<400000 else 60]: print("  ",r[0],round(r[1],5),round(r[2],5),r[3],r[4])
if len(sys.argv)>2:
    x,y=map(float,sys.argv[2].split(","))
    print("== near"); 
    for r in rows:
        if abs(r[1]-x)<.0022 and abs(r[2]-y)<.0022: print("  ",r[0],round(r[1],5),round(r[2],5),r[3],r[5])
