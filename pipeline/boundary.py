"""Find the country's outline in `osmium export` of its boundary relations.

usage: python pipeline/boundary.py exported.geojson --code MY -o boundary.geojson

Uses the admin_level 2 area with the country's ISO code. Where that can't be assembled (a
maritime border that runs outside the Geofabrik extract, as Malaysia's does), it falls back to
the union of the country's states (admin_level 4, ISO3166-2 "MY-..."). Fails if neither exists,
so a wrong code stops the build.
"""
import argparse, json, sys

import shapely
from shapely.geometry import mapping, shape

ap = argparse.ArgumentParser()
ap.add_argument("exported")
ap.add_argument("--code", required=True)
ap.add_argument("-o", "--out", required=True)
a = ap.parse_args()
code = a.code.upper()
feats = json.load(open(a.exported))["features"]
props = lambda f: f["properties"]
keep = [f for f in feats if props(f).get("admin_level") == "2"
        and code in (props(f).get("ISO3166-1"), props(f).get("ISO3166-1:alpha2"))]
how = "country"
if not keep:
    keep = [f for f in feats if props(f).get("admin_level") == "4"
            and str(props(f).get("ISO3166-2", "")).startswith(code + "-")]
    how = f"{len(keep)} states"
if not keep:
    found = sorted({(props(f).get("admin_level"), props(f).get("ISO3166-1") or props(f).get("ISO3166-2"),
                     props(f).get("name")) for f in feats}, key=str)[:40]
    sys.exit(f"no outline for {code} in {a.exported}; areas found: {found}")
# One merged feature: `osmium extract -p` reads only the first polygon in a GeoJSON file.
outline = shapely.union_all([shape(f["geometry"]).buffer(0) for f in keep])
json.dump({"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {}, "geometry": mapping(outline)}]},
          open(a.out, "w"))
print(f"boundary: {how}: {', '.join(sorted(str(props(f).get('name')) for f in keep))}")
