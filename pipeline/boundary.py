"""Find the country's outline in `osmium export` of its boundary relations.

usage: python pipeline/boundary.py exported.geojson --code MY [--fallback ne_admin1.geojson] -o boundary.geojson

Uses the area with the country's ISO code: admin_level 2, or 3 or 4 for a territory
such as Hong Kong. Where that can't be assembled (a
maritime border that runs outside the Geofabrik extract, as Malaysia's does), it falls back to
the union of the country's states (admin_level 4, ISO3166-2 "MY-..."). Fails if neither exists,
so a wrong code stops the build.

A state whose own border also runs outside the extract (Sabah) is filled from Natural Earth's
admin-1 polygons (--fallback): grown 22 km (the territorial sea) for offshore islands, minus the other
countries' land, so it never takes a neighbour's town.
"""
import argparse, json, sys

import shapely
from shapely.geometry import mapping, shape

ap = argparse.ArgumentParser()
ap.add_argument("exported")
ap.add_argument("--code", required=True)
ap.add_argument("--fallback", help="Natural Earth ne_10m_admin_1_states_provinces.geojson")
ap.add_argument("-o", "--out", required=True)
a = ap.parse_args()
code = a.code.upper()
feats = json.load(open(a.exported))["features"]
props = lambda f: f["properties"]
iso = [f for f in feats if code in (props(f).get("ISO3166-1"), props(f).get("ISO3166-1:alpha2"))]
# Hong Kong, Macau and Puerto Rico have their own ISO code but sit below admin_level 2.
keep = [f for f in iso if props(f).get("admin_level") == "2"] or \
       [f for f in iso if props(f).get("admin_level") in ("3", "4")]
how = "country"
if not keep:
    keep = [f for f in feats if props(f).get("admin_level") == "4"
            and str(props(f).get("ISO3166-2", "")).startswith(code + "-")]
    how = f"{len(keep)} states"
if not keep:
    found = sorted({(props(f).get("admin_level"), props(f).get("ISO3166-1") or props(f).get("ISO3166-2"),
                     props(f).get("name")) for f in feats}, key=str)[:40]
    sys.exit(f"no outline for {code} in {a.exported}; areas found: {found}")
outline = shapely.union_all([shape(f["geometry"]).buffer(0) for f in keep])
if a.fallback and how != "country":
    ne = json.load(open(a.fallback))["features"]
    have = {props(f).get("ISO3166-2") for f in keep}
    missing = [f for f in ne if f["properties"].get("iso_a2") == code and f["properties"].get("iso_3166_2") not in have]
    if missing:
        others = shapely.union_all([shape(f["geometry"]) for f in ne if f["properties"].get("iso_a2") != code
                                    and shape(f["geometry"]).intersects(outline.envelope.buffer(2))])
        extra = shapely.union_all([shape(f["geometry"]).buffer(0.2) for f in missing]).difference(others).difference(outline)
        outline = outline.union(extra)
        how += f" + {', '.join(f['properties']['name'] for f in missing)} from Natural Earth"
# One merged feature: `osmium extract -p` reads only the first polygon in a GeoJSON file.
json.dump({"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {}, "geometry": mapping(outline)}]},
          open(a.out, "w"))
print(f"boundary: {how}: {', '.join(sorted(str(props(f).get('name')) for f in keep))}")
