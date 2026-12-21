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
assert len(f["buildings"]) == 241, len(f["buildings"])      # 240 blocks + 1 courtyard school
assert len(f["roads"]) == 26, len(f["roads"])               # the tunnel is left out
assert any(len(b[2]) == 2 for b in f["buildings"])          # courtyard kept as a hole
m = json.load(open(f"{t}/release/manifest.json"))
assert set(m["lods"]) == {"island", "area", "street"}
assert m["attribution"].startswith("©")
print("tests passed")
PY
rm -rf "$T"
