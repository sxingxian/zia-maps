"""Read an OSM extract and write the features the 3D build needs, in local metres.

usage: python pipeline/extract.py COUNTRY.osm.pbf --bbox W S E N [--land land.geojson] -o features.json.gz
"""
import argparse, gzip, json

import osmium
import shapely
from shapely import wkb
from shapely.geometry import box, shape

from geo import (GREEN, HEIGHT, DEFAULT_HEIGHT, ROADS, WATER, WOODED, Proj, building_style, colour, min_height,
                 parse_height, roof)

WKB = osmium.geom.WKBFactory()


def matches(tags, table):
    return any(tags.get(k) in v for k, v in table.items())


class Reader(osmium.SimpleHandler):
    def __init__(self, proj, clip):
        super().__init__()
        self.p, self.clip = proj, clip
        self.buildings, self.parts, self.green, self.water, self.roads, self.trees = [], [], [], [], [], []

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
        elif t.get("building:part") and t.get("building:part") != "no":
            kind = "part"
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
        if kind in ("building", "part"):
            b = t.get("building") or t.get("building:part")
            h = parse_height(t) or HEIGHT.get(b, DEFAULT_HEIGHT)
            z0 = min(min_height(t), h - 1)
            shape, rh = roof(t)
            rec = {"h": round(h, 1), "z0": round(max(z0, 0), 1), "s": building_style(t, h),
                   "c": colour(t.get("building:colour")), "rc": colour(t.get("roof:colour")), "r": shape, "rh": rh}
            (self.buildings if kind == "building" else self.parts).append((rec, g))
        elif kind == "green":
            self.green.append((matches(t, WOODED), g))
        else:
            self.water.append(g)


def with_parts(outlines, parts):
    """OSM's 3D convention: when parts (podium, tower, crown) cover a building, draw the parts, not the outline."""
    if not parts:
        return outlines
    tree = shapely.STRtree([g for _, g in parts])
    out = []
    for rec, g in outlines:
        inside = [parts[i][1] for i in tree.query(g, predicate="intersects")
                  if g.contains(parts[i][1].representative_point())]
        if inside and shapely.union_all(inside).intersection(g).area >= 0.8 * g.area:
            continue
        out.append((rec, g))
    return out + parts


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
        "green": [{"w": w, "g": rg} for w, g in r.green for rg in rings(g)],
        "buildings": [{**rec, "g": rg} for rec, g in with_parts(r.buildings, r.parts) for rg in rings(g)],
        "roads": [[c, layer, l] for c, layer, g in r.roads for l in line(g)],
        "trees": r.trees,
    }
    with gzip.open(a.out, "wt") as f:
        json.dump(out, f, separators=(",", ":"))
    print("extracted", {k: len(v) for k, v in out.items() if isinstance(v, list)})


if __name__ == "__main__":
    main()
