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
assert len(f["buildings"]) == 243, len(f["buildings"])      # 240 blocks, courtyard school, 2 overlapping
assert len(f["roads"]) == 26, len(f["roads"])               # the tunnel is left out
assert any(len(b[2]) == 2 for b in f["buildings"])          # courtyard kept as a hole
sys.path.insert(0, ".")
from build import prepare
import shapely
for lod in ("street", "area"):
    d = prepare(f, lod)
    g = d["green"]
    assert abs(shapely.union_all(g).area - sum(p.area for p in g)) < 1, "stacked green areas must be merged"
    b = d["buildings"]
    tree = shapely.STRtree([p for p, _ in b])
    for i, (p, h) in enumerate(b):
        for j in tree.query(p, predicate="intersects"):
            if j != i and abs(b[j][1] - h) < 0.5:
                assert p.intersection(b[j][0]).area < 1, "same-height roofs must not overlap"
m = json.load(open(f"{t}/release/manifest.json"))
assert set(m["lods"]) == {"island", "area", "street"}
assert m["attribution"].startswith("©")
print("tests passed")
PY
rm -rf "$T"
