#!/usr/bin/env bash
# End-to-end test on a small made-up town: extract -> Blender build -> Draco -> package -> verify.
set -euo pipefail
PY=${PY:-python}
(cd "$(dirname "$0")" && $PY -m unittest discover -p "test_*.py")
T=$(mktemp -d)
ROOT=$(cd "$(dirname "$0")/.." && pwd)
BBOX=$($PY "$ROOT/tests/make_fixture.py" "$T/in")
cd "$ROOT/pipeline"
$PY - <<'PY'  # junk height tags seen in real OSM data must not crash the build
from geo import parse_height, windowless
assert [windowless(t) for t in ({"building": "roof"}, {"building": "yes", "amenity": "shelter"}, {"building": "yes", "man_made": "water_tower"},
        {"building:part": "yes"}, {"building": "apartments"}, {"building": "yes", "man_made": "works"})] == ["open", "open", "plain", None, None, None]
assert parse_height({"height": "m"}) is None and parse_height({"height": " "}) is None
assert parse_height({"height": "12 m"}) == 12 and parse_height({"building:levels": "3"}) == 3 * 3.2 + 1.5
PY
$PY extract.py "$T/in/town.osm" --bbox $BBOX --land "$T/in/land.geojson" -o "$T/features.json.gz"
$PY build.py "$T/features.json.gz" -o "$T/build" 2>&1 | grep -E '^(island|area|street):'
node compress.mjs "$T/build"
(cd "$T" && mkdir -p keys && $PY "$ROOT/pipeline/keygen.py" > keys/test-private.pem)
ZIA_MAP_SIGNING_KEY="$(cat "$T/keys/test-private.pem")" \
  $PY package.py "$T/build" --code TEST --name "Test town" --version test --features "$T/features.json.gz" -o "$T/release"
$PY verify.py "$T/release" --public "$T/keys/manifest-public.pem"
$PY - "$T" <<'PY'
import json, sys
t = sys.argv[1]
f = json.load(__import__("gzip").open(f"{t}/features.json.gz", "rt"))
bs = f["buildings"]
assert len(bs) == 281, len(bs)  # a station entrance (the station under it is left out), 240 blocks, school, 2 overlapping, 2 tower parts (outline dropped), 6 shophouses, house, mosque, HDB, 26 homes
assert any(b["s"] == "hdb" for b in bs)
assert [b["h"] for b in bs if b.get("bare") == "open"] == [4.5]
assert any(b["z0"] == 20 and b["c"] == "#8899aa" for b in bs)    # tower part on its podium
assert not any(b["h"] == 120 and b["z0"] == 0 for b in bs)       # covered outline replaced by parts
assert sum(1 for b in bs if b["r"] == "dome") == 1
assert sorted(b["u"] for b in bs if "u" in b) == ["entrance", "mosque", "school"]
assert len(f["roads"]) == 26, len(f["roads"])               # the tunnel is left out
assert any(len(b["g"]) == 2 for b in bs)                     # courtyard kept as a hole
assert any(g["w"] for g in f["green"]) and not all(g["w"] for g in f["green"])
sys.path.insert(0, ".")
from geo import colour, roof_colour, building_style, Proj
p = Proj(117.9, -2.5)                                          # Mercator: exact round trip, true scale at origin
assert all(abs(a - b) < 1e-9 for a, b in zip(p.inv(*p(95.0, 6.0)), (95.0, 6.0)))
x, y = p(117.9 + 1 / 3600, -2.5 + 1 / 3600)
assert abs(x - 30.90) < 0.02 and abs(y - 30.72) < 0.02, (x, y)
assert building_style({"building": "residential"}, 60) == "residential"  # tall flats are not glass towers
assert building_style({"building": "office"}, 60) == "tower"
assert roof_colour("#ff3333") == roof_colour("red") != colour("red") and roof_colour("#8899aa") == "#8899aa"
assert colour("#8899aa") == "#8899aa" and colour("#ff3333") == "#c75a5a", colour("#ff3333")  # web red toned down
from build import prepare, valid
from shapely.geometry import Polygon
assert valid(Polygon([(0, 0), (40, 20), (40, 0), (0, 30)])).is_valid  # self-crossing outline is fixed, not fatal
import shapely
for lod in ("street", "area"):
    d = prepare(f, lod)
    g = d["green"]
    assert abs(shapely.union_all(g).area - sum(p.area for p in g)) < 1, "stacked green areas must be merged"
    b = d["buildings"]
    tree = shapely.STRtree([p for _, p in b])
    for i, (r, p) in enumerate(b):
        for j in tree.query(p, predicate="intersects"):
            if j != i and abs(b[j][0]["h"] - r["h"]) < 0.5:
                assert p.intersection(b[j][1]).area < 1, "same-height roofs must not overlap"
m = json.load(open(f"{t}/release/manifest.json"))
assert set(m["lods"]) == {"island", "area", "street"}
sys.path.insert(0, "../tests"); from packtiles import tiles_of
trees = [tr for tile in tiles_of(f"{t}/release", "street") for tr in tile.get("trees", [])]
assert len(trees) > 100, len(trees)                               # mapped + park + street trees
signs = lambda lod, kind: [[s[0], *s[3:]] for tile in tiles_of(f"{t}/release", lod) for s in tile.get(kind, [])]
assert signs("area", "stations") == [["Town", [["CC1", "#fa9e0d"], ["NS1", "#dc241f"]]]], signs("area", "stations")
assert signs("street", "stops") == [["Opp Town Station"]] and not signs("street", "stations"), signs("street", "stops")
on_pitch = [tr for tr in trees if -50 < tr[0] < 70 and 700 < tr[1] < 780]
assert not on_pitch, on_pitch[:3]                                 # open fields stay open
assert m["attribution"].startswith("©") and "data.gov.sg" not in m["attribution"]
import glob, struct
names = set()
for g in glob.glob(f"{t}/build/tiles/street_*.glb"):  # compressed tiles keep every material name
    raw = open(g, "rb").read(); n = struct.unpack_from("<I", raw, 12)[0]
    names |= {mt["name"] for mt in json.loads(raw[20:20 + n])["materials"]}
assert {"roof", "plant", "wall_hdb", "wall_tower"} <= names, names
PY

# The detailed street level, on the same town with a few painted lines and one known housing block.
mkdir -p "$T/open" && $PY - "$T" $BBOX <<'PY'
import json, sys
t, (w, s, e, n) = sys.argv[1], map(float, sys.argv[2:])
x0, y0, m = (w + e) / 2, (s + n) / 2, 1 / 111320
line = lambda pts, **p: json.dumps({"type": "Feature", "properties": p, "geometry": {"type": "LineString", "coordinates": [[x0 + x * m, y0 + y * m, 0] for x, y in pts]}}) + "\n"
open(f"{t}/open/lane.geojsonl", "w").writelines([line([(-300, -5), (300, -5)], TYP_CD="B"), line([(-300, -8), (300, -8)], TYP_CD="I"), line([(0, 0), (9, 9)], TYP_CD="NEW")])
open(f"{t}/open/kerb.geojsonl", "w").writelines([line([(-300, -10), (300, -10)], Description="At-grade"), line([(-300, 600), (300, 600)], Description="1st level elevated")])
open(f"{t}/open/carpark.geojsonl", "w").write(line([(0, 0), (9, 9)], OBJECTID=1))
ring = [[x0 + x * m, y0 + y * m] for x, y in [(690, 390), (760, 390), (760, 460), (690, 460), (690, 390)]]
open(f"{t}/open/plan.geojsonl", "w").write(json.dumps({"type": "Feature", "properties": {"LU_DESC": "PLACE OF WORSHIP"}, "geometry": {"type": "Polygon", "coordinates": [ring]}}) + "\n")
open(f"{t}/open/hdb.csv", "w").write("blk_no,street,max_floor_lvl,residential,multistorey_carpark\n123A,TOA PAYOH CTRL,21,Y,N\n")
spot = lambda x, y, **p: json.dumps({"type": "Feature", "properties": p, "geometry": {"type": "Point", "coordinates": [x0 + x * m, y0 + y * m]}}) + "\n"
open(f"{t}/open/busstop.geojsonl", "w").write(spot(40, 9, BUS_STOP_NUM="1"))
open(f"{t}/open/signal.geojsonl", "w").writelines([spot(90, 9, TYP_NAM="Ground Signal", BEARG_NUM=90.0), spot(90, 9, TYP_NAM="Pedestrian Signal", BEARG_NUM=180.0)])
PY
$PY detail.py "$T/in/town.osm" --features "$T/features.json.gz" --data "$T/open" -o "$T/detail" --jobs 2 2>&1 | grep -E '^(detail|street):'
node compress.mjs "$T/detail"
$PY - "$T" <<'PY'
import json, sys, glob, struct
t = sys.argv[1]
from detail import MATERIALS, address, digits, open_data
from geo import Proj
assert address("12a", "Upper Bukit Timah Road") == ("12A", "UPP BT TIMAH RD")
marks, kerbs, blocks, outlines, stops, signals, plan = open_data(f"{t}/open", Proj(103.85, 1.3))
assert len(outlines) == len(stops) == 1 and [k for _, k in plan] == ["PLACE OF WORSHIP"] and [k for _, k in signals] == [("Ground Signal", 90), ("Pedestrian Signal", 180)]
assert len(marks) == 3 and len(kerbs) == 1, "a kerb up on a flyover does not lie on the ground"
assert set("0123456789ABCD") <= digits().keys()
found, high = set(), 0
for g in glob.glob(f"{t}/detail/tiles/*.glb"):
    raw = open(g, "rb").read(); n = struct.unpack_from("<I", raw, 12)[0]; j = json.loads(raw[20:20 + n])
    names = [x["name"] for x in j["materials"]]
    assert set(names) <= set(MATERIALS), names
    found |= set(names)
    for mesh in j["meshes"]:
        for p in mesh["primitives"]:
            if names[p["material"]] == "wall_corridor":
                high = max(high, j["accessors"][p["attributes"]["POSITION"]]["max"][1])
assert {"pave", "paint", "wall_corridor", "wall_gable", "wall_plain", "lamp", "road_major", "green"} <= found, found
assert abs(high - (3.2 + 20 * 2.8 + .6)) < .2, high  # its true 21 floors, not the map's 12
tiles = json.load(open(f"{t}/detail/street.json"))["tiles"]
assert [s[0] for f in tiles for s in f.get("stops", [])] == ["Opp Town Station"]
trees = [x for f in tiles for x in f.get("trees", [])]
assert len(trees) > 100 and not [x for x in trees if -50 < x[0] < 70 and 700 < x[1] < 780], "open fields stay open"
PY

# The same town built in regions (as big countries are) must give the same tiles.
read W S E N <<< "$BBOX"
ORIGIN="$($PY -c "print(($W + $E) / 2, ($S + $N) / 2)")"
$PY regions.py "$T/in/town.osm" --origin $ORIGIN --unit 2000 --limit 150 | sed 's/^matrix=//' > "$T/regions.json"
$PY - "$T" "$ORIGIN" <<'PY'
import json, subprocess, sys
t, origin = sys.argv[1], sys.argv[2].split()
rows = json.load(open(f"{t}/regions.json"))
regions = [(j, n, r) for j in rows for n, r in enumerate(j["regions"])]
assert len(rows) >= 2 and len(regions) >= 4, rows                # split into regions plus the island level
assert any(len(j["regions"]) > 1 for j in rows), rows             # small regions share a job
island = [r for j in rows if j["lods"] == "island" for r in j["regions"]]
assert len(island) == 4, island  # the town sits on the origin, so it touches four 256 km squares
for j, n, r in regions:
    extra = ["--region", *r["region"].split()] + (["--only", "island"] if j["lods"] == "island" else [])
    subprocess.run([sys.executable, "extract.py", f"{t}/in/town.osm", "--bbox", *r["bbox"].split(), "--origin", *origin,
                    "--land", f"{t}/in/land.geojson", "-o", f"{t}/{j['id']}-{n}.json.gz", *extra], check=True, capture_output=True)
    subprocess.run([sys.executable, "build.py", f"{t}/{j['id']}-{n}.json.gz", "-o", f"{t}/parts/{j['id']}-{n}", "--lods", j["lods"]],
                   check=True, capture_output=True)
PY
# A country outline keeps the neighbour out: only the west half of the town is "ours".
$PY - "$T" $BBOX <<'PY'
import json, sys
t, (w, s, e, n) = sys.argv[1], map(float, sys.argv[2:])
half = [[w, s], [(w + e) / 2, s], [(w + e) / 2, n], [w, n], [w, s]]
exported = {"type": "FeatureCollection", "features": [
    {"type": "Feature", "properties": {"admin_level": "2", "ISO3166-1": "TT", "name": "Test"},
     "geometry": {"type": "Polygon", "coordinates": [half]}},
    {"type": "Feature", "properties": {"admin_level": "4", "name": "A state"},
     "geometry": {"type": "Polygon", "coordinates": [[[w, s], [e, s], [e, n], [w, s]]]}}]}
json.dump(exported, open(f"{t}/rel.geojson", "w"))
PY
$PY boundary.py "$T/rel.geojson" --code TT -o "$T/boundary.geojson" >/dev/null
$PY - "$T" <<'PY'
import json, subprocess, sys
t = sys.argv[1]                       # no country area (border outside the extract): states are used
j = json.load(open(f"{t}/rel.geojson"))
j["features"][0]["properties"] = {"admin_level": "4", "ISO3166-2": "TT-01"}
json.dump(j, open(f"{t}/states.geojson", "w"))
out = subprocess.run([sys.executable, "boundary.py", f"{t}/states.geojson", "--code", "TT", "-o", f"{t}/b2.geojson"],
                     check=True, capture_output=True, text=True).stdout
assert "1 states" in out, out
j["features"][0]["properties"] = {"admin_level": "3", "ISO3166-1": "TT", "name": "Territory"}   # as Hong Kong is
json.dump(j, open(f"{t}/terr.geojson", "w"))
out = subprocess.run([sys.executable, "boundary.py", f"{t}/terr.geojson", "--code", "TT", "-o", f"{t}/b4.geojson"],
                     check=True, capture_output=True, text=True).stdout
assert "country: Territory" in out, out
assert len(json.load(open(f"{t}/b2.geojson"))["features"]) == 1   # osmium extract -p reads one feature
g = j["features"][0]["geometry"]["coordinates"][0]                 # a second state only Natural Earth has
x0, x1 = g[1][0], g[1][0] + (g[1][0] - g[0][0])
ne = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"iso_a2": "TT", "iso_3166_2": "TT-02", "name": "East"},
      "geometry": {"type": "Polygon", "coordinates": [[[x0, g[0][1]], [x1, g[0][1]], [x1, g[2][1]], [x0, g[2][1]], [x0, g[0][1]]]]}}]}
json.dump(ne, open(f"{t}/ne.geojson", "w"))
out = subprocess.run([sys.executable, "boundary.py", f"{t}/states.geojson", "--code", "TT", "--fallback", f"{t}/ne.geojson",
                      "-o", f"{t}/b3.geojson"], check=True, capture_output=True, text=True).stdout
assert "East from Natural Earth" in out, out
PY
# A US state is grown a little into the next state, but not into another country.
$PY - "$T" <<'PY'
import json, subprocess, sys
from shapely.geometry import box, mapping, shape
t = sys.argv[1]
f = lambda p, g: {"type": "Feature", "properties": p, "geometry": mapping(g)}
fc = lambda *fs: {"type": "FeatureCollection", "features": list(fs)}
json.dump(fc(f({"admin_level": "4", "ISO3166-2": "US-NY", "name": "NY"}, box(0, 0, 2, 2)),
             f({"admin_level": "4", "ISO3166-2": "US-NJ", "name": "NJ"}, box(2, 0, 4, 2))), open(f"{t}/us.geojson", "w"))
json.dump(fc(f({"iso_a2": "CA", "iso_3166_2": "CA-ON", "name": "Ontario"}, box(-1, 2, 5, 4)),
             f({"iso_a2": "US", "iso_3166_2": "US-AK", "name": "Alaska"}, box(8, 8, 9, 9))), open(f"{t}/ca.geojson", "w"))
run = lambda code: subprocess.run([sys.executable, "boundary.py", f"{t}/us.geojson", "--code", code, "--fallback", f"{t}/ca.geojson",
                                   "-o", f"{t}/ny.geojson"], capture_output=True, text=True)
r = run("US-NY"); assert r.returncode == 0, r.stderr
w, s, e, n = shape(json.load(open(f"{t}/ny.geojson"))["features"][0]["geometry"]).bounds
assert abs(e - 2.3) < 1e-6 and abs(n - 2) < 1e-6, (e, n)
r = run("US-AK"); assert r.returncode == 0, r.stderr  # only Natural Earth has it
assert run("US-ZZ").returncode, "a state that is not there must stop the build"
PY
# A country on the date line comes out in one piece, with every id and tag kept.
mkdir -p "$T/fj" && $PY - "$T/fj" <<'PY'
import json, sys, osmium
from shapely.geometry import MultiPolygon, box, mapping
d = sys.argv[1]
w = osmium.SimpleWriter(f"{d}/country.osm.pbf")
for i, lon in enumerate((179.9, 180, -180, -179.9)):
    w.add_node(osmium.osm.mutable.Node(id=i + 1, version=1, location=(lon, -17)))
w.add_way(osmium.osm.mutable.Way(id=9, version=1, nodes=[1, 2], tags={"highway": "primary"}))
w.close()
fc = lambda g: {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {}, "geometry": mapping(g)}]}
east, west = box(179, -18, 180, -16), box(-180, -18, -179, -16)
json.dump(fc(MultiPolygon([east, west])), open(f"{d}/boundary.geojson", "w"))
json.dump(fc(east), open(f"{d}/land-east.geojson", "w")); json.dump(fc(west), open(f"{d}/land-west.geojson", "w"))
PY
$PY dateline.py "$T/fj" >/dev/null
$PY - "$T/fj" <<'PY'
import json, sys, osmium
from shapely.geometry import shape
d, at, ways = sys.argv[1], {}, {}
for o in osmium.FileProcessor(f"{d}/country.osm.pbf"):
    if o.is_node(): at[o.id] = round(o.location.lon, 6)
    else: ways[o.id] = dict(o.tags)
assert at == {1: -0.1, 2: 0, 3: 0, 4: 0.1} and ways == {9: {"highway": "primary"}}, (at, ways)
g = shape(json.load(open(f"{d}/boundary.geojson"))["features"][0]["geometry"])
assert g.geom_type == "Polygon" and all(abs(a - b) < 1e-5 for a, b in zip(g.bounds, (-1, -18, 1, -16))), g.bounds
assert len(json.load(open(f"{d}/land.geojson"))["features"]) == 2
PY
if $PY boundary.py "$T/rel.geojson" --code XX -o "$T/none.geojson" 2>/dev/null; then
  echo "a wrong relation must stop the build"; exit 1
fi
$PY extract.py "$T/in/town.osm" --bbox $BBOX --boundary "$T/boundary.geojson" -o "$T/west.json.gz" >/dev/null
# A border that crosses itself (China's did) must still clip, not crash union_all.
$PY - $BBOX "$T/bowtie.geojson" <<'PY'
import json, sys
w, s, e, n = map(float, sys.argv[1:5])
ring = [[w - 1, s - 1], [e + 1, n + 1], [e + 1, s - 1], [w - 1, n + 1], [w - 1, s - 1]]
json.dump({"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {},
           "geometry": {"type": "Polygon", "coordinates": [ring]}}]}, open(sys.argv[5], "w"))
PY
$PY extract.py "$T/in/town.osm" --bbox $BBOX --boundary "$T/bowtie.geojson" -o "$T/bowtie.json.gz" >/dev/null
$PY - "$T" <<'PY'
import gzip, json, sys
f = json.load(gzip.open(f"{sys.argv[1]}/west.json.gz", "rt"))
xs = [x for b in f["buildings"] for x, _ in b["g"][0]]
assert xs and max(xs) <= 0.5, max(xs)
PY
$PY package.py "$T"/parts/* --code TEST --name "Test town" --version test --origin $ORIGIN -o "$T/release-parts" >/dev/null
$PY - "$T" <<'PY'
import json, sys
t = sys.argv[1]
sys.path.insert(0, "../tests"); from packtiles import tiles_of
for lod in ("island", "area", "street"):
    a = {x["file"]: x for x in tiles_of(f"{t}/release", lod)}
    b = {x["file"]: x for x in tiles_of(f"{t}/release-parts", lod)}
    assert a.keys() == b.keys(), (lod, a.keys() ^ b.keys())
    for f in a:
        assert len(a[f].get("trees", [])) == len(b[f].get("trees", [])), f
PY
# Blocks are cut by size and laid end to end in pack files: force both with tiny limits.
$PY package.py "$T"/parts/* --code TEST --name "Test town" --version test --origin $ORIGIN \
  --target 30000 --pack-bytes 60000 -o "$T/release-small" >/dev/null
$PY verify.py "$T/release-small" >/dev/null
$PY - "$T" <<'PY'
import json, os, re, sys
t = sys.argv[1]
sys.path.insert(0, "../tests"); from packtiles import tiles_of
m = json.load(open(f"{t}/release-small/manifest.json"))
arcs = m["archives"]
assert m["format"] == 4 and len({a["size"] for a in arcs}) > 1, "expected blocks of several sizes"
assert len(m["packs"]) > 1, "expected several pack files"
assert sorted(os.listdir(f"{t}/release-small")) == sorted(["manifest.json"] + [p["file"] for p in m["packs"]])
for p in m["packs"]:
    assert re.fullmatch(r"test_\d+\.pack", p["file"]) and (p["bytes"] <= 60000 or sum(a["pack"] == p["file"] for a in arcs) == 1), p
for a in arcs:
    assert re.fullmatch(r"test_(island|area|street)_\d+_-?\d+_-?\d+\.zip", a["file"]), a["file"]
    assert a["bytes"] <= 30000 + 2000 or a["tiles"] == 1, a  # zip headers and index.json add a little
for lod in ("island", "area", "street"):
    assert {x["file"] for x in tiles_of(f"{t}/release", lod)} == {x["file"] for x in tiles_of(f"{t}/release-small", lod)}, lod
PY
# A pack with a changed byte must fail verification.
$PY - "$T" <<'PY'
import json, sys
t = sys.argv[1]; m = json.load(open(f"{t}/release-small/manifest.json"))
a = m["archives"][-1]; p = f"{t}/release-small/{a['pack']}"
b = bytearray(open(p, "rb").read()); b[a["offset"] + 10] ^= 1; open(p, "wb").write(b)
PY
if $PY verify.py "$T/release-small" >/dev/null 2>&1; then echo "verify missed a changed pack"; exit 1; fi
echo "tests passed"
rm -rf "$T"
