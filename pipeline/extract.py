"""Read an OSM extract and write the features the 3D build needs, in local metres.

usage: python pipeline/extract.py COUNTRY.osm.pbf --bbox W S E N [--land land.geojson] -o features.json.gz
"""
import argparse, gzip, json

import osmium
import shapely
from shapely import wkb
from shapely.geometry import box, shape

from geo import GREEN, HEIGHT, DEFAULT_HEIGHT, ROADS, WATER, Proj, parse_height

WKB = osmium.geom.WKBFactory()


def matches(tags, table):
    return any(tags.get(k) in v for k, v in table.items())


class Reader(osmium.SimpleHandler):
    def __init__(self, proj, clip):
        super().__init__()
        self.p, self.clip = proj, clip
        self.buildings, self.green, self.water, self.roads, self.trees = [], [], [], [], []

    def _geom(self, raw):
        g = shapely.transform(wkb.loads(raw, hex=True), self.p.arr)
        g = g.intersection(self.clip) if not self.clip.contains(g) else g
        return None if g.is_empty else g

    def node(self, n):
        if n.tags.get("natural") == "tree" and n.location.valid():
            x, y = self.p(n.location.lon, n.location.lat)
            if self.clip.contains(shapely.Point(x, y)):
                self.trees.append([round(x, 1), round(y, 1)])

    def way(self, w):
        cls = w.tags.get("highway")
        if cls not in ROADS or w.tags.get("tunnel") in ("yes", "building_passage") or w.tags.get("area") == "yes":
            return
        try:
            g = self._geom(WKB.create_linestring(w))
        except Exception:  # broken way (missing nodes) in a clipped extract
            return
        if g is not None:
            layer = int(w.tags.get("layer", "0")) if w.tags.get("layer", "0").lstrip("-").isdigit() else 0
            self.roads.append([cls, max(layer, 0), g])

    def area(self, a):
        t = a.tags
        kind = None
        if t.get("building") and t.get("building") != "no":
            kind = "building"
        elif matches(t, WATER):
            kind = "water"
        elif matches(t, GREEN):
            kind = "green"
        if not kind:
            return
        try:
            g = self._geom(WKB.create_multipolygon(a))
        except Exception:
            return
        if g is None or g.geom_type not in ("Polygon", "MultiPolygon"):
            return
        if kind == "building":
            h = parse_height(t) or HEIGHT.get(t.get("building"), DEFAULT_HEIGHT)
            self.buildings.append([round(h, 1), t.get("building"), g])
        else:
            getattr(self, kind).append(g)


def rings(g):
    """Polygon/MultiPolygon -> [[exterior, hole, ...], ...] with 0.1 m precision."""
    polys = getattr(g, "geoms", [g])
    out = []
    for p in polys:
        if p.geom_type != "Polygon" or p.area < 1:
            continue
        p = shapely.orient_polygons(p)
        out.append([[[round(x, 1), round(y, 1)] for x, y in r.coords[:-1]] for r in [p.exterior, *p.interiors]])
    return out


def line(g):
    parts = getattr(g, "geoms", [g])
    return [[[round(x, 1), round(y, 1)] for x, y in l.coords] for l in parts if l.geom_type == "LineString"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pbf")
    ap.add_argument("--bbox", nargs=4, type=float, required=True)
    ap.add_argument("--land", help="land polygons GeoJSON (EPSG:4326) clipped to the bbox")
    ap.add_argument("-o", "--out", required=True)
    a = ap.parse_args()
    w, s, e, n = a.bbox
    p = Proj((w + e) / 2, (s + n) / 2)
    x0, y0 = p(w, s)
    x1, y1 = p(e, n)
    clip = box(x0, y0, x1, y1)

    r = Reader(p, clip)
    r.apply_file(a.pbf, locations=True)

    if a.land:
        feats = json.load(open(a.land))["features"]
        land = shapely.union_all([shapely.transform(shape(f["geometry"]), p.arr) for f in feats])
        land = land.intersection(clip)
    else:  # landlocked or no coastline data: the whole box is land
        land = clip

    out = {
        "origin": [p.lon0, p.lat0],
        "bbox_m": [round(v, 1) for v in (x0, y0, x1, y1)],
        "land": rings(land),
        "water": [rg for g in r.water for rg in rings(g)],
        "green": [rg for g in r.green for rg in rings(g)],
        "buildings": [[h, k, rg] for h, k, g in r.buildings for rg in rings(g)],
        "roads": [[c, layer, l] for c, layer, g in r.roads for l in line(g)],
        "trees": r.trees,
    }
    with gzip.open(a.out, "wt") as f:
        json.dump(out, f, separators=(",", ":"))
    print("extracted", {k: len(v) for k, v in out.items() if isinstance(v, list)})


if __name__ == "__main__":
    main()
