"""Keep the country's own outline from `osmium export` of its boundary relation.

usage: python pipeline/boundary.py exported.geojson --code MY -o boundary.geojson

Filtering by ISO code can also pull in other areas; only the admin_level 2 area whose ISO code
matches is kept. Fails if there is none, so a wrong relation id stops the build.
"""
import argparse, json, sys

ap = argparse.ArgumentParser()
ap.add_argument("exported")
ap.add_argument("--code", required=True)
ap.add_argument("-o", "--out", required=True)
a = ap.parse_args()
feats = json.load(open(a.exported))["features"]
keep = [f for f in feats
        if f["properties"].get("admin_level") == "2"
        and a.code.upper() in (f["properties"].get("ISO3166-1"), f["properties"].get("ISO3166-1:alpha2"))]
if not keep:
    sys.exit(f"no admin_level 2 area with ISO code {a.code} in {a.exported}: check the code and the Geofabrik extract")
json.dump({"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {}, "geometry": f["geometry"]}
                                                     for f in keep]}, open(a.out, "w"))
print(f"boundary: {keep[0]['properties'].get('name')}")
