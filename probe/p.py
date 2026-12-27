import collections, sys, osmium, shapely, math
from osmium.geom import WKBFactory
W = WKBFactory(); C = collections.Counter
USE = {"amenity": None, "leisure": None, "shop": {"mall","supermarket","department_store"}, "tourism": None, "healthcare": None, "building": None}
GROUND = {"amenity": {"place_of_worship","school","college","university","hospital","kindergarten","fuel","marketplace","police","fire_station"}, "landuse": {"religious","industrial","commercial","retail"}, "leisure": {"stadium","sports_centre"}}
B, N, G = [], [], []
class H(osmium.SimpleHandler):
    def node(self, n):
        t = n.tags
        if n.location.valid() and any(k in t for k in ("amenity","leisure","shop","tourism","healthcare","office","historic")): N.append((n.location.lon, n.location.lat, dict((x.k, x.v) for x in t)))
    def area(self, a):
        t = a.tags; b = t.get("building","no") != "no"; p = t.get("building:part","no") != "no"
        g = any(t.get(k) in v for k, v in GROUND.items())
        if not (b or p or g): return
        try: q = shapely.from_wkb(W.create_multipolygon(a))
        except Exception: return
        (B if b else P if p else G).append((q, dict((x.k, x.v) for x in t)))
P = []
H().apply_file(sys.argv[1], locations=True)
print("buildings", len(B), "parts", len(P), "nodes", len(N), "grounds", len(G))
print("types", C(t["building"] for _, t in B).most_common(60))
tree = shapely.STRtree([q for q, _ in B])
area = lambda q: q.area * 111320**2 * math.cos(math.radians(q.centroid.y))
inside = collections.defaultdict(list)
pts = shapely.points([(x, y) for x, y, _ in N])
for i, k in zip(*tree.query(pts, predicate="within")): inside[k].append(N[i][2])
gt = shapely.STRtree([q for q, _ in G])
on = collections.defaultdict(list)
reps = [q.representative_point() for q, _ in B]
for i, k in zip(*gt.query(reps, predicate="within")): on[i].append(G[k][1])
def size(k): return round(area(B[k][0]))
W_B = {"church","chapel","cathedral","mosque","temple","shrine","synagogue","monastery","religious","kingdom_hall","pagoda","gurdwara","basilica"}
how = C(); ex = collections.defaultdict(list)
grounds = collections.defaultdict(list)
for k, (q, t) in enumerate(B):
    own = t.get("amenity") == "place_of_worship"; bt = t["building"] in W_B
    nd = [x for x in inside[k] if x.get("amenity") == "place_of_worship"]; gr = [x for x in on[k] if x.get("amenity") == "place_of_worship" or x.get("landuse") == "religious"]
    if not (own or bt or nd or gr): continue
    rel = (t.get("religion") or (nd and nd[0].get("religion")) or (gr and gr[0].get("religion")) or "?")
    key = ("own" if own else "", "type" if bt else "", "node" if nd else "", "ground" if gr else "", rel)
    how[key] += 1; how[("ALL",rel,t["building"])] += 1
    for f in ("height","building:levels","roof:shape","denomination","building:colour"):
        if f in t: how[("has",rel,f)] += 1
    if t.get("denomination"): how[("den",rel,t["denomination"])] += 1
    ex[key].append((size(k), round(q.centroid.x,5), round(q.centroid.y,5), len(inside[k]), {a: b for a, b in t.items() if not a.startswith(("addr","name:","wiki","source","contact"))}))
for x in how.most_common(130): print("HOW", *x)
for k, v in ex.items():
    if len(v) > 4:
        s = sorted(v, key=lambda e: e[0]); print("SIZES", k, len(v), [s[int(len(s)*f)][0] for f in (0,.1,.25,.5,.75,.9,.99)])
        for e in v[:: max(1, len(v)//4)][:4]: print("    ", str(e)[:420])
# every use: how many buildings of it have which building= value, height, by own tag, a node or the grounds
tab = collections.defaultdict(C)
for k, (q, t) in enumerate(B):
    for key in ("amenity","leisure","shop","tourism","healthcare","man_made","office","aeroway","railway","power"):
        v = t.get(key)
        if v: tab[(key, v if key in ("amenity","leisure","tourism","man_made","aeroway","railway") or v in ("mall","supermarket") else "*")][("own", t["building"], "h" if "height" in t or "building:levels" in t else "-")] += 1
    for x in on[k]:
        for key in ("amenity","leisure"):
            if x.get(key) in GROUND[key]: tab[(key, x[key])][("ground", t["building"], "h" if "height" in t or "building:levels" in t else "-")] += 1
for k, c in sorted(tab.items(), key=lambda x: -sum(x[1].values()))[:60]: print("USE", k, sum(c.values()), c.most_common(9))
if len(sys.argv) > 2:
    x, y = map(float, sys.argv[2].split(","))
    for q, t in B + G + P:
        if q.distance(shapely.Point(x, y)) < .0006: print("NEAR", round(area(q)), t, [(round((a-x)*111320), round((b-y)*111320)) for a, b in getattr(q, "geoms", [q])[0].exterior.coords])
    for a, b, t in N:
        if abs(a-x) < .0008 and abs(b-y) < .0008: print("NODE", round(a,5), round(b,5), t)
