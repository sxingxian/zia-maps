"""Read an OSM extract and write the features the 3D build needs, in local metres.

usage: python pipeline/extract.py COUNTRY.osm.pbf --bbox W S E N [--land land.geojson] -o features.json.gz
       [--origin LON LAT] [--boundary country.geojson] [--region X0 Y0 X1 Y1] [--only island]

Big countries are built in regions: --region is the square (in the country's metres) whose
tiles this run builds; --bbox should reach a little past it so edge buildings are whole.
--only island keeps just what the island level draws, so it can read a whole country.
"""
import argparse, gzip, json

import osmium
import shapely
from shapely import wkb
from shapely.geometry import box, shape

from stops import TRACKS, Stops
from uses import Uses, made
from geo import (GREEN, HEIGHT, DEFAULT_HEIGHT, LODS, Doors, ROADS, WATER, WOODED, Proj, building_style, buried, colour, entrance,
                 finished, level_rank, meant, min_height, parse_height, roof, roof_colour, windowless)

WKB = osmium.geom.WKBFactory()


def matches(tags, table):
    return any(tags.get(k) in v for k, v in table.items())


class Reader(osmium.SimpleHandler):
    def __init__(self, proj, clip, only=None, code=""):
        super().__init__()
        self.p, self.clip, self.only = proj, clip, only and LODS[only]
        self.doors, self.uses, self.stops = Doors(), Uses(proj, code), Stops()
        self.rank = level_rank(only) if only else 99
        self.buildings, self.parts, self.green, self.water, self.roads, self.trees, self.wheels = [], [], [], [], [], [], []

    def _geom(self, raw):
        g = shapely.transform(wkb.loads(raw, hex=True), self.p.arr)
        g = g.intersection(self.clip) if not self.clip.contains(g) else g
        return None if g.is_empty else g

    def node(self, n):
        if Uses.wants(n.tags) and n.location.valid() and not self.only:
            self.uses.node(n.tags, *self.p(n.location.lon, n.location.lat))
        if (n.tags.get("highway") == "bus_stop" or n.tags.get("railway") in ("station", "halt")) and n.location.valid() and not self.only:
            x, y = self.p(n.location.lon, n.location.lat)
            if self.clip.contains(shapely.Point(x, y)):
                self.stops.add(n.tags, x, y)
        if n.tags.get("railway") == "subway_entrance" and n.location.valid():
            self.doors.add(*self.p(n.location.lon, n.location.lat))
        if n.tags.get("natural") == "tree" and n.location.valid() and not self.only:
            x, y = self.p(n.location.lon, n.location.lat)
            if self.clip.contains(shapely.Point(x, y)):
                self.trees.append([round(x, 1), round(y, 1)])

    def way(self, w):
        if w.tags.get("railway") in TRACKS and not self.only:
            try:  # the whole of it: a station at the edge of a region may have its track beyond
                self.stops.tracks.append(shapely.transform(wkb.loads(WKB.create_linestring(w), hex=True), self.p.arr))
            except Exception:  # broken way (missing nodes) in a clipped extract
                pass
        cls = w.tags.get("highway")
        if cls not in ROADS or w.tags.get("tunnel") in ("yes", "building_passage") or w.tags.get("area") == "yes":
            return
        if level_rank(ROADS[cls][1]) > self.rank:
            return
        try:
            g = self._geom(WKB.create_linestring(w))
        except Exception:  # broken way (missing nodes) in a clipped extract
            return
        if g is not None:
            layer = int(w.tags.get("layer", "0")) if w.tags.get("layer", "0").lstrip("-").isdigit() else 0
            self.roads.append([cls, max(layer, 0), g])

    def station(self, a):
        try:
            g = self._geom(WKB.create_multipolygon(a))
        except Exception:
            return
        if g is not None:
            self.stops.add(a.tags, g.centroid.x, g.centroid.y)

    def area(self, a):
        t = meant(finished(a.tags))
        kind = None
        if t.get("railway") in ("station", "halt") and not self.only:
            self.station(a)
        around = not self.only and Uses.is_ground(t)
        if t.get("building") and t.get("building") != "no":
            kind = "building"
        elif t.get("building:part") and t.get("building:part") != "no":
            kind = "part"
        elif matches(t, WATER):
            kind = "water"
        elif matches(t, GREEN):
            kind = "green"
        if not (kind or around) or (kind in ("building", "part") and buried(t)):
            return
        try:
            g = self._geom(WKB.create_multipolygon(a))
        except Exception:
            return
        if g is None or g.geom_type not in ("Polygon", "MultiPolygon"):
            return
        if around and kind not in ("building", "part"):
            self.uses.ground(t, g)
        if not kind:
            return
        if self.only and g.area < (self.only["min_footprint"] if kind in ("building", "part") else self.only["min_area"]):
            return
        if t.get("attraction") == "big_wheel":
            self.wheels.append(g)
        if kind in ("building", "part"):
            b = t.get("building") or t.get("building:part")
            low = self.doors.at and entrance(t, g.area) if kind == "building" else None
            low = low if low and self.doors.by(g) else None
            h = low or parse_height(t) or HEIGHT.get(b, DEFAULT_HEIGHT)
            if self.only and h < self.only["min_height"]:
                return
            z0 = min(min_height(t), h - 1)
            shape, rh = roof(t)
            rec = {"h": round(h, 1), "z0": round(max(z0, 0), 1), "s": building_style(t, h),
                   "c": colour(t.get("building:colour")), "rc": roof_colour(t.get("roof:colour")), "r": shape, "rh": rh}
            if low or windowless(t):
                rec["bare"] = "open" if low else windowless(t)
            if not self.only and kind == "building":
                if low:
                    rec["u"] = "entrance"
                elif b == "train_station" and (parse_height({"height": t.get("layer")}) or 0) >= 1 and g.area > 600:
                    rec["u"] = "platforms"
                else:
                    self.uses.note(t, rec)
            if made(t, g) and not self.only and rec["z0"] == 0:
                rec["u"] = made(t, g)
            if t.get("building:material") == "grass":
                rec["m"] = "grass"
            # a roof that is round from the ground up: a glasshouse
            if t.get("roof:shape") in ("round", "dome") and (parse_height({"height": t.get("roof:height", "0")}) or 0) >= h > 15:
                rec["shell"] = True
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
        here = [parts[i] for i in tree.query(g, predicate="intersects") if g.contains(parts[i][1].representative_point())]
        inside = [q for _, q in here]
        if inside and rec.get("t"):  # its name goes on the part one sees most of
            part = max(((r, q) for r, q in here if not r.get("bare") and "u" not in r and r.get("r") in (None, "flat")),
                       key=lambda x: x[1].length * (x[0]["h"] - x[0]["z0"]), default=None)
            if part:
                part[0].update({"u": "named", **{k: rec[k] for k in ("t", "way", "cc") if k in rec}, **({"mark": "police"} if rec["u"] == "police" else {})})
        if inside and shapely.union_all(inside).intersection(g).area >= 0.8 * g.area:
            continue
        if inside and "u" in rec:  # mapped in 3D, at least a part of it: leave the shape to that
            low = min((r["h"] for r, _ in here if not r["z0"]), default=9.0)
            rec = {k: v for k, v in rec.items() if k not in ("u", "t")} | {"h": min(rec["h"] or 9.0, low)}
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
    ap.add_argument("--origin", nargs=2, type=float, help="the country's origin (default: bbox centre)")
    ap.add_argument("--boundary", help="country outline GeoJSON (EPSG:4326): keeps neighbours out")
    ap.add_argument("--region", nargs=4, type=float, help="build only tiles in this box, in metres")
    ap.add_argument("--only", choices=["island"])
    ap.add_argument("--code", default="", help="the country (ISO 3166-1), for the shapes of its temples")
    a = ap.parse_args()
    w, s, e, n = a.bbox
    p = Proj(*(a.origin or ((w + e) / 2, (s + n) / 2)))
    x0, y0 = p(w, s)
    x1, y1 = p(e, n)
    clip = box(x0, y0, x1, y1)
    if a.boundary:
        # make_valid: an OSM border can touch itself (China's did), which union_all refuses
        border = shapely.union_all([shapely.make_valid(shapely.transform(shape(f["geometry"]), p.arr))
                                    for f in json.load(open(a.boundary))["features"]])
        clip = clip.intersection(border)
        x0, y0, x1, y1 = clip.bounds
    shapely.prepare(clip)

    r = Reader(p, clip, a.only, a.code)
    r.apply_file(a.pbf, locations=True)
    r.uses.settle(r.buildings)
    r.uses.face(r.buildings, [g for c, _, g in r.roads if c != "service"])
    for rec, _ in r.buildings:
        if "u" in rec:
            rec["cc"] = a.code

    if a.land:
        feats = json.load(open(a.land))["features"]
        land = shapely.union_all([shapely.transform(shape(f["geometry"]), p.arr) for f in feats])
        land = land.intersection(clip)
    else:  # landlocked or no coastline data: the whole box is land
        land = clip

    out = {
        "origin": [p.lon0, p.lat0],
        "bbox_m": [round(v, 1) for v in (x0, y0, x1, y1)],
        **({"tiles_m": [max(a.region[0], x0), max(a.region[1], y0), min(a.region[2], x1), min(a.region[3], y1)]}
           if a.region else {}),
        "land": rings(land),
        "water": [rg for g in r.water for rg in rings(g)],
        "green": [{"w": w, "g": rg} for w, g in r.green for rg in rings(g)],
        "buildings": [{**rec, "g": rg} for rec, g in with_parts(r.buildings, r.parts) for rg in rings(g)],
        "roads": [[c, layer, l] for c, layer, g in r.roads for l in line(g)],
        "trees": r.trees,
        **r.stops.settle(),
        "wheels": [rg for g in r.wheels for rg in rings(g)],
    }
    with gzip.open(a.out, "wt") as f:
        json.dump(out, f, separators=(",", ":"))
    print("extracted", {k: len(v) for k, v in out.items() if isinstance(v, list)})


if __name__ == "__main__":
    main()
