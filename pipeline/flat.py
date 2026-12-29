"""The 2D map of a country, for phones that cannot draw the 3D one: vector tiles for MapLibre, in two levels.

usage: python pipeline/flat.py COUNTRY.osm.pbf --boundary boundary.geojson --land land.geojson -o build

wide: the whole country from high up (zoom 8 to 11). near: streets, buildings and names (12 to 14; the phone draws 14 from there on).
A near tile covers what the wide one shows of its spot (`base`), so a part that is not on the phone yet still has the big roads.
Writes build/<level>.json and build/tiles/<level>-<z>-<x>-<y>.pbf, which package.py puts into blocks like the tiles of the 3D map.
With -o build.tar they go straight into that file: Canada has millions, and reading them all back takes half an hour.

Layers: base (near only), water, green (kind: wood, park), built (n: house number), roads (c: class, name, b: bridge, t: tunnel),
rails, names (kind, name, r: the lower, the sooner it shows; `line`: colour of a station's line).
"""
import argparse, hashlib, io, json, os, pathlib, re, sqlite3, subprocess, tarfile, tempfile, zlib

import osmium
import shapely
from osmium.filter import KeyFilter
from shapely import wkb
from shapely.geometry import mapping, shape

from geo import FLAT, GREEN, WATER, WOODED
from stops import TRACKS, Stops, called
from uses import CALLED, PUBLIC, SERVES

KEYS = ("highway", "railway", "building", "natural", "landuse", "leisure", "waterway", "place", "amenity", "tourism", "shop")

# class of a road: (the same on all links to it), first zoom
ROADS = {"motorway": 8, "trunk": 8, "primary": 9, "secondary": 10, "tertiary": 11, "residential": 12, "unclassified": 12, "living_street": 13,
         "pedestrian": 13, "service": 14, "cycleway": 14, "footway": 14, "path": 14, "steps": 14}
CLASS = {**{k: k for k in ("motorway", "trunk", "primary", "secondary", "tertiary")}, "residential": "street", "unclassified": "street", "living_street": "street",
         "pedestrian": "street", "service": "service", "cycleway": "path", "footway": "path", "path": "path", "steps": "path"}
TOWNS = {"city": (0, 8), "town": (1, 9), "suburb": (3, 11), "village": (3, 11), "island": (3, 11), "quarter": (5, 13), "neighbourhood": (6, 14)}  # rank, first zoom
NAMED = {"hospital": 4, "school": 7, "police": 7, "fire": 7, "clinic": 7, "library": 7, "court": 7, "community": 7, "market": 6, "worship": 8, "mall": 5,
         "museum": 6, "hotel": 8, "park": 6, "sight": 5, "stadium": 5}


# too many and too small to be found by: they would fill the map
SMALL = {"kindergarten", "childcare", "clinic", "food_court", "nursing_home"}


def use(t):
    """What a named place is, for its sign, or None"""
    if t.get("amenity") == "place_of_worship":
        return "worship"
    kind = SERVES["amenity"].get(t.get("amenity"))
    if kind in PUBLIC and t.get("amenity") not in SMALL:
        return kind
    if t.get("shop") in ("mall", "department_store"):
        return "mall"
    if t.get("tourism") in ("attraction", "zoo", "theme_park", "aquarium", "viewpoint"):
        return "sight"
    if t.get("tourism") in ("museum", "gallery"):
        return "museum"
    if t.get("tourism") == "hotel":
        return "hotel"
    if t.get("leisure") in ("park", "nature_reserve"):
        return "park"
    if t.get("leisure") == "stadium":
        return "stadium"
    if "building" in t or t.get("amenity") in SMALL:  # a polyclinic, a hawker centre
        kind = next((k for k, words in CALLED if re.search(words, t.get("name", ""), re.I)), None)
        return kind if kind in PUBLIC else None
    return None


def is_in(t, table):
    return any(t.get(k) in v for k, v in table.items())


class Layers:
    def __init__(self, folder):
        self.folder, self.files = pathlib.Path(folder), {}

    def add(self, level, layer, g, first, last=None, **props):
        f = self.files.get((level, layer)) or self.files.setdefault((level, layer), open(self.folder / f"{level}.{layer}", "w"))
        zooms = {"minzoom": max(first, FLAT[level][0])} | ({"maxzoom": last} if last else {})
        json.dump({"type": "Feature", "tippecanoe": zooms, "properties": {k: v for k, v in props.items() if v not in (None, "", False)}, "geometry": g},
                  f, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")

    def close(self):
        for f in self.files.values():
            f.close()


def read(pbf, out):
    """Sort the country's things into the layers."""
    make, stops, seen, towns = osmium.geom.WKBFactory(), Stops(), set(), []
    keys = KeyFilter(*KEYS)
    lost = 0

    def geo(f, o):
        nonlocal lost
        try:
            return wkb.loads(f(o), hex=True)
        except Exception:  # an outline that is not whole in the extract
            lost += 1

    def name(t, at):
        kind, town = use(t), TOWNS.get(t.get("place"))
        said = called(t)
        if not said or not (kind or town):
            return
        if town:
            towns.append((town, said, at, t["place"]))
            return
        key = (said.casefold(), kind, round(at.x, 3), round(at.y, 3))  # often mapped as a point and an area
        if key in seen:
            return
        seen.add(key)
        out.add("near", "names", mapping(at), 14 if NAMED[kind] > 5 else 13, name=said, kind=kind, r=NAMED[kind])

    # this kind of index grows in place: big countries have hundreds of millions of points
    for o in osmium.FileProcessor(pbf).with_locations("sparse_mmap_array").with_areas(keys).with_filter(keys):
        t = {k.k: k.v for k in o.tags}
        if o.is_node():
            if not o.location.valid():
                continue
            at = shapely.Point(o.location.lon, o.location.lat)
            if t.get("railway") in ("station", "halt"):
                stops.add(t, at.x * DEGREE, at.y * DEGREE)
            else:
                name(t, at)
        elif o.is_way() and ("highway" in t or t.get("railway") in TRACKS) and t.get("area") != "yes":
            road = t.get("highway", "")
            c = CLASS.get(road.removesuffix("_link"))
            if not c and t.get("railway") not in TRACKS:
                continue
            g = geo(make.create_linestring, o)
            if g is None:
                continue
            under = t.get("tunnel") not in (None, "no")
            if t.get("railway") in TRACKS:
                stops.tracks.append(shapely.transform(g, lambda xy: xy * DEGREE))
                if t.get("service") in ("yard", "siding", "spur", "crossover") or under:
                    continue
                out.add("wide", "rails", mapping(g), 10)
                out.add("near", "rails", mapping(g), 12)
            elif not (c == "path" and (under or t.get("footway") in ("sidewalk", "crossing"))):
                first = ROADS[road.removesuffix("_link")] + (1 if road.endswith("_link") else 0)
                said = called(t) if c not in ("service", "path") else None
                props = {"c": c, "b": t.get("bridge") not in (None, "no"), "t": under}
                if first <= FLAT["wide"][1]:
                    out.add("wide", "roads", mapping(g), first, c=c)
                out.add("near", "roads", mapping(g), first, name=said, **props)
        elif o.is_area():
            building = t.get("building") not in (None, "no") and t.get("location") != "underground"
            water, green = is_in(t, WATER) and not building, is_in(t, GREEN) and not building
            if not (building or water or green or use(t) or t.get("railway") == "station" or t.get("place") in TOWNS):
                continue
            g = geo(make.create_multipolygon, o)
            if g is None:
                continue
            if building:
                out.add("near", "built", mapping(g), 14, n=t.get("addr:housenumber", "")[:8])
            elif water or green:
                layer, props = ("water", {}) if water else ("green", {"kind": "wood" if is_in(t, {k: v & {"forest", "wood", "scrub", "nature_reserve"} for k, v in WOODED.items()}) else "park"})
                if g.area > 2e-5:  # about a quarter of a square km: what can be seen from high up
                    out.add("wide", layer, mapping(g), 8, **props)
                out.add("near", layer, mapping(g), 12, **props)
            middle = g.representative_point()
            if t.get("railway") == "station":
                stops.add(t, middle.x * DEGREE, middle.y * DEGREE)
            else:
                name(t, middle)
    held = {}
    for (rank, first), said, at, place in sorted(towns, key=lambda x: (x[0], x[1], x[2].x, x[2].y)):
        # one name of a town, a city and the island it is on: the first is enough
        others = held.setdefault(said.casefold(), [])
        if any(at.distance(o) < (.3 if r < 2 else .04) for o, r in others):
            continue
        others.append((at, rank))
        for level, (_, last) in FLAT.items():
            if first <= last:
                out.add(level, "names", mapping(at), first, name=said, kind=place, r=rank)
    for said, x, y, codes in stops.settle()["stations"]:
        out.add("near", "names", mapping(shapely.Point(x / DEGREE, y / DEGREE)), 12, name=said, kind="station", r=2,
                line=codes[0][1] if codes else None, code=" ".join(c for c, _ in codes) or None)
    if lost:
        print(f"{lost} outlines that are not whole were left out")


DEGREE = 111_320  # stops.py thinks in metres; near enough to tell stations apart


def shore(boundary, land, out):
    """The sea around the country, and what lies under everything."""
    b = shapely.union_all([shape(f["geometry"]) for f in json.load(open(boundary))["features"]])
    near = shapely.make_valid(b.simplify(.002).buffer(.02))
    wide = shapely.box(*near.buffer(1).bounds)
    ground = [shapely.make_valid(shape(f["geometry"])) for f in json.load(open(land))["features"]]
    tree = shapely.STRtree(ground)
    for level, area in (("wide", wide), ("near", near)):
        # in squares: one outline of all the sea of a country is slow to cut
        w, s, e, n = area.bounds
        step = 1 if level == "wide" else .25
        y = s
        while y < n:
            x = w
            while x < e:
                part = shapely.intersection(shapely.box(x, y, min(x + step, e), min(y + step, n)), area)
                if not part.is_empty:
                    if level == "near":
                        out.add(level, "base", mapping(part), 12)
                    sea = part.difference(shapely.union_all([ground[k] for k in tree.query(part)]))
                    if sea.area:
                        for g in getattr(sea, "geoms", [sea]):
                            if g.geom_type == "Polygon":
                                out.add(level, "water", mapping(g), FLAT[level][0])
                x += step
            y += step


class Tar:
    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.file = tarfile.open(path, "w")

    def put(self, name, data):
        info = tarfile.TarInfo(name)
        info.size = len(data)
        self.file.addfile(info, io.BytesIO(data))
        self.file.members.clear()  # it would remember each of them

    def close(self):
        self.file.close()


class Folder:
    def __init__(self, path):
        self.path = path
        (path / "tiles").mkdir(parents=True, exist_ok=True)

    def put(self, name, data):
        (self.path / name).write_bytes(data)

    def close(self):
        pass


def tiles(folder, out, turned=False):
    for level, (first, last) in FLAT.items():
        made = pathlib.Path(folder) / f"{level}.mbtiles"  # one file: millions of small ones fill the disk
        layers = [a for f in sorted(pathlib.Path(folder).glob(f"{level}.*")) if f.is_file() for a in ("-L", f"{f.suffix[1:]}:{f}")]
        subprocess.run(["tippecanoe", "-q", "-o", str(made), "-Z", str(first), "-z", str(last), "--no-tile-compression", "--no-feature-limit", "--no-tile-size-limit",
                        "-r1", "--simplification=4", "--no-simplification-of-shared-nodes", "-b", "32", "-P", *layers], check=True)
        found, db = [], sqlite3.connect(made)
        # Open sea, or nothing but forest: such a tile comes again and again, and the wide map under it shows the same. In Canada they are most of all
        plain = set(db.execute("SELECT zoom_level, tile_data FROM tiles WHERE length(tile_data) < 400 GROUP BY 1, 2 HAVING count(*) > 8")) if level == "near" else set()
        for z, x, y, data in db.execute("SELECT zoom_level, tile_column, tile_row, tile_data FROM tiles ORDER BY 1, 2, 3"):
            if (z, data) in plain:
                continue
            y = 2 ** z - 1 - y  # counted from the south there
            if turned:  # dateline.py turned the country half way round: back to where it lies
                x = (x + 2 ** (z - 1)) % 2 ** z
            name = f"{level}-{z}-{x}-{y}.pbf"
            out.put(f"tiles/{name}", data)
            up = z - first
            found.append({"i": x >> up, "j": y >> up, "file": name, "bytes": len(zlib.compress(data)), "sha256": hashlib.sha256(data).hexdigest()})
        db.close()
        made.unlink()
        if not found:
            raise SystemExit(f"no {level} tiles")
        out.put(f"{level}.json", json.dumps({"tiles": found}, separators=(",", ":")).encode())
        print(f"{level}: {len(found)} tiles, {sum(t['bytes'] for t in found) / 1e6:.1f} MB, largest tile {max(t['bytes'] for t in found) / 1e3:.0f} KB")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pbf")
    ap.add_argument("--boundary", required=True)
    ap.add_argument("--land", required=True)
    ap.add_argument("-o", "--out", required=True, type=pathlib.Path)
    ap.add_argument("--turned", action="store_true", help="the country crosses the date line (dateline.py)")
    a = ap.parse_args()
    with tempfile.TemporaryDirectory(dir=os.environ.get("RUNNER_TEMP")) as folder:
        layers = Layers(folder)
        read(a.pbf, layers)
        shore(a.boundary, a.land, layers)
        layers.close()
        out = (Tar if a.out.suffix == ".tar" else Folder)(a.out)
        tiles(folder, out, a.turned)
        out.close()


if __name__ == "__main__":
    main()
