"""First look at what the map knows of the trains (replaced by the builder)."""
import sys, collections
import osmium
rel, st, ex = [], [], []
names = {}
for o in osmium.FileProcessor(sys.argv[1], osmium.osm.RELATION):
    t = dict(o.tags)
    if t.get("route") in ("subway", "light_rail", "monorail", "train", "tram") or t.get("route_master") in ("subway", "light_rail", "train") or t.get("public_transport") == "stop_area" and any("rail" in k or "subway" in k or "station" in k for k in t):
        rel.append((o.id, t, [(m.type, m.ref, m.role) for m in o.members]))
want = {(m[0], m[1]) for _, t, ms in rel for m in ms}
for o in osmium.FileProcessor(sys.argv[1], osmium.osm.NODE | osmium.osm.WAY):
    t = dict(o.tags)
    k = ("n" if o.is_node() else "w", o.id)
    if k in want and t: names[k] = t
    if not o.is_node(): continue
    if t.get("railway") in ("station", "halt", "stop"): st.append((o.id, t, o.location.lon, o.location.lat))
    if t.get("railway") in ("subway_entrance", "train_station_entrance"): ex.append((o.id, t, o.location.lon, o.location.lat))
for i, t, ms in rel:
    if "route" not in t: continue
    print("ROUTE", i, t)
    c = collections.Counter((m[0], m[2]) for m in ms); print("   ", dict(c))
    print("   ", " > ".join(f"{names.get((a, b), {}).get('name', '?')}[{names.get((a, b), {}).get('ref', '')}]" for a, b, r in ms if r.startswith("stop")))
for i, t, ms in [r for r in rel if "route_master" in r[1]]: print("MASTER", i, t, len(ms))
a = [r for r in rel if r[1].get("public_transport") == "stop_area"]; print("AREAS", len(a)); [print("  ", *x[:2], x[2][:14]) for x in a[:6]]
print("STATIONS", len(st))
for s in st: print("  ", s[0], s[1].get("railway"), s[1].get("station"), s[1].get("name"), s[1].get("ref"), s[1].get("network"), round(s[2], 5), round(s[3], 5), s[1].get("construction", ""), s[1].get("opening_date", ""))
print("EXITS", len(ex)); [print("  ", x) for x in ex[:25]]
print("exits without ref", sum("ref" not in x[1] for x in ex))
