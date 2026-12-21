#!/usr/bin/env bash
# End-to-end test on a small made-up town: extract -> Blender build -> Draco -> package -> verify.
set -euo pipefail
PY=${PY:-python}
T=$(mktemp -d)
ROOT=$(cd "$(dirname "$0")/.." && pwd)
BBOX=$($PY "$ROOT/tests/make_fixture.py" "$T/in")
cd "$ROOT/pipeline"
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
assert len(bs) == 280, len(bs)  # 240 blocks, school, 2 overlapping, 2 tower parts (outline dropped), 6 shophouses, house, mosque, HDB, 26 homes
assert any(b["s"] == "hdb" for b in bs)
assert any(b["z0"] == 20 and b["c"] == "#8899aa" for b in bs)    # tower part on its podium
assert not any(b["h"] == 120 and b["z0"] == 0 for b in bs)       # covered outline replaced by parts
assert sum(1 for b in bs if b["r"] == "dome") == 1
assert len(f["roads"]) == 26, len(f["roads"])               # the tunnel is left out
assert any(len(b["g"]) == 2 for b in bs)                     # courtyard kept as a hole
assert any(g["w"] for g in f["green"]) and not all(g["w"] for g in f["green"])
sys.path.insert(0, ".")
from geo import colour, building_style
assert building_style({"building": "residential"}, 60) == "residential"  # tall flats are not glass towers
assert building_style({"building": "office"}, 60) == "tower"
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
trees = [tr for tile in m["lods"]["street"]["tiles"] for tr in tile.get("trees", [])]
assert len(trees) > 100, len(trees)                               # mapped + park + street trees
on_pitch = [tr for tr in trees if -50 < tr[0] < 70 and 700 < tr[1] < 780]
assert not on_pitch, on_pitch[:3]                                 # open fields stay open
assert m["attribution"].startswith("©")
import glob, struct
names = set()
for g in glob.glob(f"{t}/build/tiles/street_*.glb"):  # compressed tiles keep every material name
    raw = open(g, "rb").read(); n = struct.unpack_from("<I", raw, 12)[0]
    names |= {mt["name"] for mt in json.loads(raw[20:20 + n])["materials"]}
assert {"roof", "plant", "wall_hdb", "wall_tower"} <= names, names
print("tests passed")
PY
rm -rf "$T"
