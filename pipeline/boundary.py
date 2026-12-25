"""Find the country's outline in `osmium export` of its boundary relations.

usage: python pipeline/boundary.py exported.geojson --code MY [--fallback ne_admin1.geojson] -o boundary.geojson

Uses the area with the country's ISO code: admin_level 2, or 3 or 4 for a territory
such as Hong Kong. Where that can't be assembled (a
maritime border that runs outside the Geofabrik extract, as Malaysia's does), it falls back to
the union of the country's states (admin_level 4, ISO3166-2 "MY-..."). Fails if neither exists
and Natural Earth has no such country either, so a wrong code stops the build.

A state whose own border also runs outside the extract (Sabah) is filled from Natural Earth's
admin-1 polygons (--fallback): grown 22 km (the territorial sea) for offshore islands, minus the other
countries' land, so it never takes a neighbour's town. The same goes for a whole country without a usable
border in the extract (Palestine, Tuvalu).

A US state (US-NY) is grown by about 30 km into the states around it, never into another country: New York's
map must not stop at the Hudson. Where its border can't be assembled, Natural Earth's is used.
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
nation = code[:2]
MARGIN = 0.3  # degrees
feats = json.load(open(a.exported))["features"]
props = lambda f: f["properties"]
iso = [f for f in feats if code in (props(f).get("ISO3166-1"), props(f).get("ISO3166-1:alpha2"))]
# Hong Kong, Macau and Puerto Rico have their own ISO code but sit below admin_level 2.
keep = [f for f in iso if props(f).get("admin_level") == "2"] or \
       [f for f in iso if props(f).get("admin_level") in ("3", "4")]
how = "country"
if code != nation:
    keep = [f for f in feats if props(f).get("admin_level") == "4" and props(f).get("ISO3166-2") == code]
    how = "state"
elif not keep:
    keep = [f for f in feats if props(f).get("admin_level") == "4"
            and str(props(f).get("ISO3166-2", "")).startswith(code + "-")]
    how = f"{len(keep)} states"
ne = json.load(open(a.fallback))["features"] if a.fallback else []
if code != nation and not keep:  # its border runs outside the extracts: Alaska's at sea, Illinois's in Lake Michigan
    keep = [f for f in ne if f["properties"].get("iso_3166_2") == code]
    how = "state"
    if not keep:
        sys.exit(f"no outline for {code} in {a.exported} or Natural Earth")
if not keep and not any(f["properties"].get("iso_a2") == code for f in ne):
    found = sorted({(props(f).get("admin_level"), props(f).get("ISO3166-1") or props(f).get("ISO3166-2"),
                     props(f).get("name")) for f in feats}, key=str)[:40]
    sys.exit(f"no outline for {code} in {a.exported}; areas found: {found}")
outline = shapely.union_all([shape(f["geometry"]).buffer(0) for f in keep])
if how == "state":
    grown = outline.buffer(MARGIN)
    abroad = [shape(f["geometry"]) for f in ne if f["properties"].get("iso_a2") != nation and shape(f["geometry"]).intersects(grown)]
    outline = outline.union(grown.difference(shapely.union_all(abroad))).intersection(shapely.box(-180, -90, 180, 90))
elif how != "country":
    have = {props(f).get("ISO3166-2") for f in keep}
    missing = [f for f in ne if f["properties"].get("iso_a2") == code and f["properties"].get("iso_3166_2") not in have]
    if missing:
        near = shapely.union_all([outline, *(shape(f["geometry"]) for f in missing)]).envelope.buffer(2)
        others = shapely.union_all([shape(f["geometry"]) for f in ne if f["properties"].get("iso_a2") != code
                                    and shape(f["geometry"]).intersects(near)])
        extra = shapely.union_all([shape(f["geometry"]).buffer(0.2) for f in missing]).difference(others).difference(outline)
        outline = outline.union(extra).intersection(shapely.box(-180, -90, 180, 90))
        how += f" + {', '.join(f['properties']['name'] for f in missing)} from Natural Earth"
# One merged feature: `osmium extract -p` reads only the first polygon in a GeoJSON file.
json.dump({"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {}, "geometry": mapping(outline)}]},
          open(a.out, "w"))
print(f"boundary: {how}: {', '.join(sorted(str(props(f).get('name')) for f in keep))}")
