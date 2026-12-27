"""Street tiles with much more in them, for a country whose government publishes the data. Singapore so far.

usage: python pipeline/detail.py COUNTRY.osm.pbf --features features.json.gz --data work/detail -o out/ [--jobs N]

The features are what extract.py wrote for the part to build; this writes out/tiles/street_*.glb and out/street.json
in place of build.py's street level. DATA holds what fetch_detail.sh fetched from data.gov.sg:
  lane.geojsonl  every painted line on the roads (LTA)     kerb.geojsonl  every kerb (LTA)
  hdb.csv        floors and use of every public housing block (HDB)
  carpark.geojsonl  outlines of the car parks of public housing (HDB)
  busstop.geojsonl, signal.geojsonl  every bus stop and traffic signal (LTA)
  plan.geojsonl  what each piece of land is for (URA's Master Plan)

On top of the plain street level: roads as wide as their lanes, painted lines, kerbs, pavements, zebra crossings,
car parks with their bays (carparks.py), covered walkways, courts, pools, playgrounds and lawns, and housing blocks with their true floors,
corridors, void decks, roof tanks and block numbers. Flyovers, bridges, ramps and railway viaducts are raised
(bridges.py), and big wheels, planted towers and glass domes get a shape (landmarks.py).
Bus stops, traffic signals, lamp posts, pavilions and what is on playgrounds: fixtures.py. New material names, all with a colour per vertex unless noted:
  pave (no colour), paint (anything flat and coloured), wall_corridor, wall_gable, wall_plain, wall_dark.

Filled in by us, because no open data has it: wall colours nobody mapped, which side of a block the corridor is on,
grass on open ground in estates, where most trees and all lamp posts stand, and the single bays of car parks.
"""
import argparse, csv, gzip, json, logging, math, multiprocessing, os, random, re, time

import numpy as np
import osmium
import shapely
from shapely import wkb
from shapely.geometry import LineString, Point, Polygon, box, shape
from shapely.ops import substring

import bridges
import build
import carparks
import fixtures
import landmarks
import shapes
from buildings import FLAT_ROOF, PALETTE, STEEL_POST, add_building, hex_rgb, prism, seed, standing
from extract import matches, with_parts
from geo import (DEFAULT_HEIGHT, GREEN, HEIGHT, LODS, MAJOR, ROADS, WATER, WOODED, Doors, Proj, building_style, buried, colour, entrance,
                 finished, meant, min_height, parse_height, roof, roof_colour, windowless)
from mesh import MeshBuf
from stops import inside
from uses import PLAN, Uses, made

HERE = os.path.dirname(os.path.abspath(__file__))
T = LODS["street"]["tile"]
MARGIN = 40  # metres read past a tile's edge, so what crosses the edge meets its other half
MIN_BUILDINGS = 5  # fewer than the plain level asks for: there is more than buildings to show
MATERIALS = [*build.MATERIALS, "pave", "paint", "wall_corridor", "wall_gable", "wall_dark", "lamp"]
FOOT = {"footway", "path", "cycleway", "pedestrian", "steps"}
FOOT_WIDTH = {"footway": 2.0, "steps": 2.0, "path": 1.6, "cycleway": 2.4, "pedestrian": 5.0}
WKB = osmium.geom.WKBFactory()
as_polys = build.as_polys

# Heights of the flat layers, in metres. The area level lies under them, so nothing goes below 0.
Z = {"land": 0.0, "green": 0.04, "water": 0.06, "pavement": 0.07, "pave": 0.085, "road": 0.10, "road_major": 0.12,
     "court": 0.13, "paint": 0.16, "kerb": 0.24}

WHITE, YELLOW, RED = (0.86, 0.86, 0.84), (0.86, 0.66, 0.12), (0.60, 0.16, 0.12)
# LTA's codes for painted lines: width and colour. Double lines are drawn as one wide one.
SOLID = {"F": (.15, WHITE), "M": (.2, WHITE), "J": (.3, WHITE), "K": (.12, WHITE), "H": (.3, WHITE), "R": (.3, WHITE),
         "T": (.15, WHITE), "Z": (.2, WHITE), "U": (.2, WHITE), "I": (.28, YELLOW), "N": (.15, YELLOW), "L": (.3, YELLOW),
         "G": (.15, YELLOW), "P": (.2, YELLOW), "O": (.12, YELLOW), "S": (.15, YELLOW), "Y": (.2, YELLOW),
         "V": (.6, YELLOW), "Q": (.4, YELLOW), "Q1": (.15, RED)}
# ... and for broken ones: painted, gap, width, colour
DASHED = {"A": (1, 1, .13, WHITE), "A1": (1, 1, .13, YELLOW), "A2": (1, 1, .2, WHITE), "A3": (1, 1, .3, YELLOW),
          "A4": (1, .6, .2, WHITE), "A5": (1, 3, .13, WHITE), "A6": (1, 1, .2, YELLOW), "B": (2, 4, .13, WHITE),
          "B1": (2, 10, .13, WHITE), "B2": (2, 4, .25, WHITE), "C": (4, 2, .13, WHITE), "D": (1, 1, .25, WHITE),
          "E": (2.75, 2.75, .15, WHITE), "Q2": (1, 1, .15, RED)}

# Housing blocks: wall and accent, where OSM has no colour
BLOCKS = [((.93, .92, .88), (.72, .36, .24)), ((.92, .90, .84), (.24, .45, .58)), ((.94, .92, .88), (.38, .55, .38)),
          ((.93, .90, .82), (.82, .60, .24)), ((.90, .91, .90), (.45, .38, .55)), ((.94, .91, .86), (.62, .30, .30))]
CONCRETE = (.62, .61, .58)
DECK, FLOOR = 3.2, 2.8  # the open ground floor and the floors above it, as the app draws them
COURTS = {"tennis": ((.16, .36, .52), (.20, .42, .30)), "basketball": ((.55, .27, .20), (.28, .42, .36)),
          "badminton": ((.20, .42, .34), (.20, .42, .34))}
COURT = ((.25, .44, .50), (.25, .44, .50))
FIELDS = {"soccer", "football", "rugby", "cricket", "hockey", "athletics", "baseball", "softball", "golf"}

# HDB writes streets short ("TOA PAYOH CTRL"), OSM in full
SHORT = {"LORONG": "LOR", "ROAD": "RD", "STREET": "ST", "AVENUE": "AVE", "NORTH": "NTH", "SOUTH": "STH", "CENTRAL": "CTRL",
         "DRIVE": "DR", "CRESCENT": "CRES", "BUKIT": "BT", "UPPER": "UPP", "CLOSE": "CL", "PLACE": "PL", "TERRACE": "TER",
         "JALAN": "JLN", "KAMPONG": "KG", "TANJONG": "TG", "HEIGHTS": "HTS", "GARDENS": "GDNS", "GARDEN": "GDN",
         "COMMONWEALTH": "C'WEALTH", "PARK": "PK", "SAINT": "ST.", "MARKET": "MKT"}


def address(block, street):
    return block.upper(), " ".join(SHORT.get(w, w) for w in street.upper().replace("’", "'").split())


def digits():
    return {k: (v["w"], [Polygon(r[0], r[1:]) for r in v["p"]])
            for k, v in json.load(open(os.path.join(HERE, "letters.json"))).items()}


class Layer:
    """Shapes of one kind, found by place."""

    def __init__(self, items):  # [(geometry, what we know about it)]
        self.items = items
        self.tree = shapely.STRtree([g for g, _ in items])

    def near(self, where):
        return [self.items[i] for i in sorted(self.tree.query(where, predicate="intersects"))]

    def union(self, where):
        # clip first: one park can be a hundred tiles wide
        return shapely.union_all([g.buffer(0).intersection(where) for g, _ in self.near(where)])


class Reader(osmium.SimpleHandler):
    def __init__(self, proj, blocks, code=""):
        super().__init__()
        self.uses = Uses(proj, code)
        self.p, self.blocks = proj, blocks
        self.buildings, self.parts, self.roads, self.trees, self.rows, self.zebras = [], [], [], [], [], []
        self.pavilions, self.benches = [], []
        self.doors = Doors()
        self.wheels = []
        self.rails, self.outlines = [], []  # railways above the ground, and the outlines of bridges
        self.areas = {k: [] for k in ("green", "wood", "water", "pool", "pitch", "play", "park", "estate", "plaza")}

    def _geom(self, raw):
        return shapely.transform(wkb.loads(raw, hex=True), self.p.arr)

    def node(self, n):
        if not n.location.valid():
            return
        t = n.tags
        if t.get("natural") == "tree":
            self.trees.append(Point(self.p(n.location.lon, n.location.lat)))
        elif t.get("highway") == "crossing" and "zebra" in (t.get("crossing"), t.get("crossing_ref"), t.get("crossing:markings")):
            self.zebras.append(Point(self.p(n.location.lon, n.location.lat)))
        elif t.get("amenity") == "shelter" and t.get("shelter_type") != "public_transport":
            self.pavilions.append(Point(self.p(n.location.lon, n.location.lat)))
        elif t.get("railway") == "subway_entrance":
            self.doors.add(*self.p(n.location.lon, n.location.lat))
        elif Uses.wants(t):
            self.uses.node(t, *self.p(n.location.lon, n.location.lat))
        elif t.get("amenity") == "bench" and "level" not in t:
            self.benches.append(Point(self.p(n.location.lon, n.location.lat)))

    def way(self, w):
        t = w.tags
        c = t.get("highway")
        row = t.get("natural") == "tree_row"
        if t.get("railway") in ("rail", "subway", "light_rail", "monorail"):
            if t.get("tunnel", "no") == "no" and not t.get("layer", "0").startswith("-") and not t.get("level", "0").startswith("-"):
                try:
                    g = self._geom(WKB.create_linestring(w))
                except Exception:
                    return
                bridge, layer = t.get("bridge", "no") != "no", t.get("layer", "")
                self.rails.append({"g": g, "bridge": bridge, "layer": max(1, int(layer) if layer.isdigit() else 1) if bridge else 0,
                                   "steps": False, "foot": False, "major": False, "rail": True, "w": 4.6})
            return
        if not row and (c not in ROADS and c != "steps" or t.get("tunnel") in ("yes", "building_passage")
                        or t.get("indoor") == "yes" or t.get("area") == "yes" or t.get("layer", "0").startswith("-")):
            return
        try:
            g = self._geom(WKB.create_linestring(w))
        except Exception:  # broken way (missing nodes) in a clipped extract
            return
        if row:
            self.rows.append(g)
            return
        lanes = t.get("lanes", "")
        width = FOOT_WIDTH[c] if c in FOOT else max(int(lanes) * 3.2 if lanes.isdigit() and int(lanes) < 13 else 0, ROADS[c][0])
        bridge = t.get("bridge", "no") not in ("no", "boardwalk", "low_water_crossing")
        layer = int(t.get("layer")) if t.get("layer", "").isdigit() else 0
        self.roads.append((g, {"g": g, "bridge": bridge, "layer": max(1, layer) if bridge else 0, "steps": c == "steps",
                               "foot": c in FOOT, "major": c in MAJOR, "c": c, "w": width, "aisle": t.get("service") == "parking_aisle", "crossing": t.get("footway") == "crossing",
                               "roof": c in FOOT and t.get("covered") == "yes" and t.get("bridge") is None and t.get("level") is None}))

    def area(self, a):
        t = meant(finished(a.tags))
        kind = None
        if t.get("man_made") == "bridge":
            try:
                self.outlines.append(self._geom(WKB.create_multipolygon(a)).buffer(0))
            except Exception:
                pass
            return
        if t.get("building", "no") != "no" or t.get("building:part", "no") != "no":
            if buried(t):
                return
            kind = "building"
        elif t.get("leisure") == "swimming_pool":
            kind = "pool"
        elif t.get("leisure") == "pitch":
            kind = "pitch"
        elif t.get("leisure") in ("playground", "fitness_station"):
            kind = "play"
        elif t.get("amenity") == "parking" and t.get("parking") in (None, "surface"):
            kind = "park"
        elif t.get("highway") == "pedestrian" or t.get("place") == "square":
            kind = "plaza"
        elif matches(t, WATER):
            kind = "water"
        elif matches(t, GREEN):
            kind = "green"
        elif t.get("landuse") == "residential":
            kind = "estate"
        around = kind != "building" and Uses.is_ground(t)
        if not kind and not around:
            return
        try:
            g = self._geom(WKB.create_multipolygon(a))
        except Exception:
            return
        if g.is_empty or g.geom_type not in ("Polygon", "MultiPolygon"):
            return
        if t.get("attraction") == "big_wheel":
            self.wheels.append(g)
        if kind == "building":
            self._building(t, g)
            return
        if around:
            self.uses.ground(t, g)
            if not kind:
                return
        self.areas[kind].append((g, t.get("leisure") if kind == "play" else t.get("sport", "").split(";")[0]))
        if kind == "green" and matches(t, WOODED):
            self.areas["wood"].append((g, None))

    def _building(self, t, g):
        b = t.get("building") or t.get("building:part")
        low = entrance(t, g.area)
        low = low if low and self.doors.by(g) else None
        h = low or parse_height(t) or HEIGHT.get(b, DEFAULT_HEIGHT)
        shape_, rh = roof(t)
        rec = {"h": h, "z0": min_height(t), "s": building_style(t, h), "c": colour(t.get("building:colour")),
               "rc": roof_colour(t.get("roof:colour")), "r": shape_, "rh": rh, "m": t.get("building:material"),
               # a roof that is round from the ground up: a glasshouse
               "shell": t.get("roof:shape") in ("round", "dome") and (parse_height({"height": t.get("roof:height", "0")}) or 0) >= h > 15}
        rec["bare"] = "open" if low else windowless(t)
        rec["pavilion"] = t.get("amenity") == "shelter" and g.area < 130
        whole = t.get("building", "no") != "no"
        known = self.blocks.get(address(t.get("addr:housenumber", ""), t.get("addr:street", ""))) if whole else None
        if known and known["residential"] == "Y" and known["max_floor_lvl"].isdigit():
            rec |= {"s": "block", "h": DECK + (int(known["max_floor_lvl"]) - 1) * FLOOR + .6, "z0": 0, "no": t["addr:housenumber"]}
        elif whole and (known and known["multistorey_carpark"] == "Y" or carparks.decked(t, g.area)):
            rec |= {"s": "carpark", "z0": 0}
        elif whole:
            if low:
                rec["u"] = "entrance"
            elif b in ("train_station", "transportation") and g.area > 600:
                rec["station"] = True
            else:
                self.uses.note(t, rec)
        if made(t, g) and not rec["z0"]:
            rec["u"] = made(t, g)
        rec["h"] = round(rec["h"], 1)
        rec["z0"] = round(max(min(rec["z0"], rec["h"] - 1), 0), 1)
        (self.buildings if whole else self.parts).append((rec, g))


def open_data(folder, proj):
    """LTA's painted lines and kerbs as [(line, code)], HDB's blocks by address, the outlines of its car parks, and LTA's
    bus stops and traffic signals [(point, (kind, bearing))]."""
    def lines(name, kind="LineString"):
        for row in open(os.path.join(folder, name), encoding="utf-8"):
            f = json.loads(row.strip("\x1e\n ") or "{}")
            if f.get("geometry"):
                g = shapely.transform(shapely.force_2d(shape(f["geometry"])), proj.arr)
                for part in getattr(g, "geoms", [g]):
                    if part.geom_type == kind and (kind == "Point" or part.length > .2):
                        yield part, f["properties"]

    marks = [(g, p["TYP_CD"]) for g, p in lines("lane.geojsonl")]
    # kerbs of flyovers and underpasses do not lie on the ground
    kerbs = [(g, None) for g, p in lines("kerb.geojsonl") if not re.search("elevated|depressed", p.get("Description") or p.get("LVL_NUM") or "")]
    with open(os.path.join(folder, "hdb.csv"), encoding="utf-8-sig") as f:
        blocks = {address(r["blk_no"], r["street"]): r for r in csv.DictReader(f)}
    signals = [(g, (p.get("TYP_NAM"), p.get("BEARG_NUM"))) for g, p in lines("signal.geojsonl", "Point")]
    plan = [(g, p["LU_DESC"]) for g, p in lines("plan.geojsonl", "Polygon") if p.get("LU_DESC") in PLAN]
    return marks, kerbs, blocks, [g for g, _ in lines("carpark.geojsonl")], [g for g, _ in lines("busstop.geojsonl", "Point")], signals, plan


# --- small shapes ---

def strip(buf, line, width, z, col):
    """A painted line. `z`: its height, or what gives the height at a point."""
    c = np.asarray(line.coords)[:, :2]
    c = c[np.r_[True, np.linalg.norm(np.diff(c, axis=0), axis=1) > .02]]
    if len(c) < 2:
        return
    d = np.diff(c, axis=0)
    d /= np.linalg.norm(d, axis=1)[:, None]
    t = np.vstack([d[:1], d[:-1] + d[1:], d[-1:]])
    t /= np.maximum(np.linalg.norm(t, axis=1), 1e-6)[:, None]
    m = np.column_stack((-t[:, 1], t[:, 0])) * width / 2
    k = len(c)
    at = [z(q) for q in c] * 2 if callable(z) else [z] * k * 2
    buf.add_faces([(*q, h) for q, h in zip(np.vstack((c + m, c - m)), at)], [(k + i, k + i + 1, i + 1, i) for i in range(k - 1)], col)


def dashes(line, on, off):
    for at in np.arange(0, line.length, on + off):
        s = substring(line, at, min(at + on, line.length))
        if s.geom_type == "LineString" and s.length > .2:
            yield s


def flat(buf, g, z, col=(1, 1, 1)):
    for p in as_polys(g):
        if p.area > .3:
            buf.add_poly(shapely.orient_polygons(p), z, col)


def left(d):
    return np.array([-d[1], d[0]])


def rect(c, d, length, width):
    a, b = d * length / 2, left(d) * width / 2
    return Polygon([c - a - b, c + a - b, c + a + b, c - a + b])


def frame(p):
    """Middle, direction, length and width of the box around a shape."""
    q = np.asarray(p.minimum_rotated_rectangle.exterior.coords[:4])
    if np.linalg.norm(q[1] - q[0]) < np.linalg.norm(q[2] - q[1]):
        q = np.roll(q, -1, axis=0)
    length = np.linalg.norm(q[1] - q[0])
    return q.mean(axis=0), (q[1] - q[0]) / length, length, np.linalg.norm(q[2] - q[1])


def heading(line, at):
    a, b = line.interpolate(max(0, at - 1)), line.interpolate(min(line.length, at + 1))
    d = np.array([b.x - a.x, b.y - a.y])
    return d / max(np.linalg.norm(d), 1e-6)


# --- buildings ---

def write(buf, text, glyphs, start, along, out, z, size, col):
    """Text on a wall: from `start`, running `along`, a little `out` of it."""
    x = 0
    for ch in text:
        w, polys = glyphs[ch]
        for q in polys:
            face = MeshBuf()
            face.add_poly(shapely.orient_polygons(q), 0)
            buf.add_faces([(*(start + along * (x + vx) * size + out * .06), z + vy * size) for vx, vy, _ in face.v], face.f, col)
        x += w


def add_block(bufs, b, p, glyphs):
    """A public housing block: void deck and floors are drawn by the app from these walls."""
    rnd = seed(p)
    h = b["h"]
    wall, accent = rnd.choice(BLOCKS)
    if b.get("c"):
        accent = hex_rgb(b["c"])
    c, d, length, width = frame(p)
    n = left(d)
    p = shapely.orient_polygons(p)
    slab = length / width > 2.2
    for ring in [p.exterior, *p.interiors]:
        pts = np.asarray(ring.coords)
        seg = np.diff(pts, axis=0)
        ln = np.maximum(np.linalg.norm(seg, axis=1), 1e-6)
        out = np.column_stack((seg[:, 1], -seg[:, 0])) / ln[:, None]
        side = out @ n
        # the corridor runs along the straighter long side
        steps = [len(set(np.round(((pts[:-1] - c) @ n)[side * s > .9]))) or 99 for s in (1, -1)]
        corridor = 1 if steps[0] <= steps[1] else -1
        for k in range(len(seg)):
            end = slab and abs(side[k]) < .3 and ln[k] > 5
            name = "wall_corridor" if slab and side[k] * corridor > .9 and ln[k] > 6 else "wall_gable" if end else "wall_hdb"
            (x0, y0), (x1, y1) = pts[k], pts[k + 1]
            bufs[name].add_faces([(x0, y0, 0), (x1, y1, 0), (x1, y1, h), (x0, y0, h)], [(0, 1, 2, 3)], accent if end else wall)
            if name == "wall_hdb" and ln[k] > 5 and h > 12:  # stacks of balconies, with a fin between two flats
                bays = max(1, round(ln[k] / 12))
                along, wide = seg[k] / ln[k], ln[k] / bays
                for i in range(bays):
                    standing(bufs["wall_balcony"], pts[k] + along * wide * (i + .5), along, out[k], 3.4, 1.2, 3.6, h - .3, wall)
                    if i:
                        standing(bufs["wall_plain"], pts[k] + along * wide * i, along, out[k], .35, .9, 3.6, h + 1.1, wall)
            text = b["no"].upper()
            if end and ln[k] > 6 and all(ch in glyphs for ch in text):
                wide = sum(glyphs[ch][0] for ch in text)
                size = min(4.2, ln[k] * .7 / wide)
                write(bufs["paint"], text, glyphs, pts[k] + seg[k] / ln[k] * (ln[k] - wide * size) / 2, seg[k] / ln[k], out[k],
                      h - 2 - size * .73, size, (.95, .94, .92))
    bufs["roof"].add_poly(p, h, CONCRETE)
    for q in as_polys(p.difference(p.buffer(-.35, join_style="mitre"))):
        q = shapely.orient_polygons(q)
        bufs["wall_plain"].add_walls(q, h, h + 1.1, wall)
        bufs["roof"].add_poly(q, h + 1.1, wall)
    room = p.buffer(-2.2)
    lifts = max(1, round(length / 38)) if slab else 1
    for k in range(lifts):  # lift rooms with a water tank on top
        q = rect(c + d * ((k + .5) / lifts - .5) * length, d, min(9, length * .3), min(5.5, width * .45))
        if room.contains(q):
            prism(bufs["wall_plain"], q, h, h + 3.4, wall, CONCRETE)
            prism(bufs["wall_plain"], q.buffer(-.9, join_style="mitre"), h + 3.4, h + 5.6, accent, CONCRETE)
    for _ in range(int(length // 9)):
        q = rect(c + d * rnd.uniform(-.47, .47) * length + n * rnd.uniform(-.3, .3) * width, d, rnd.uniform(1, 2.4), rnd.uniform(.8, 1.6))
        if room.contains(q):
            prism(bufs["wall_plain"], q, h, h + rnd.uniform(.5, 1.2), CONCRETE)


def add_carpark(bufs, b, p):
    """Open floors: a dark inside with a parapet round each deck."""
    wall = hex_rgb(b["c"]) if b.get("c") else (.80, .79, .75)
    p = shapely.orient_polygons(p)
    floors = max(2, int(max(b["h"], 9) // 2.9))
    inner = p.buffer(-.7, join_style="mitre")
    for q in as_polys(inner):
        bufs["wall_dark"].add_walls(shapely.orient_polygons(q), 0, floors * 2.9, (.09, .09, .095))
    edge = as_polys(p.difference(inner))
    for k in range(1, floors + 1):
        z = k * 2.9
        bufs["wall_plain"].add_walls(p, z - .35, z + 1, wall)
        for q in edge:
            q = shapely.orient_polygons(q)
            bufs["wall_plain"].add_poly(q, z + 1, wall)
            bufs["wall_plain"].add_poly(q, z - .35, wall, down=True)
    top = floors * 2.9
    bufs["roof"].add_poly(p, top, FLAT_ROOF[0])
    # the top deck: lanes along the building with bays on both sides
    middle, d, length, width = frame(p)
    n = max(1, int(width // 16))
    lanes = [LineString((c - d * length / 2, c + d * length / 2)) for c in (middle + left(d) * width * ((k + .5) / n - .5) for k in range(n))]
    for row in carparks.bays(lanes, inner, []):
        for line in carparks.lines(row):
            strip(bufs["paint"], LineString(line), .14, top + .06, WHITE)


# --- the ground ---

def add_court(buf, p, sport):
    """A hard court with its lines. False for a field, which is grass."""
    if sport in FIELDS or p.area > 2500 or p.area < 60:
        return False
    col, around = COURTS.get(sport, COURT)
    tennis = sport == "tennis"
    flat(buf, p, Z["court"], around)
    c, d, length, width = frame(p)
    count = max(1, round(length / 17)) if tennis and length > 30 else 1
    for k in range(count):
        at = c + d * ((k + .5) / count - .5) * length
        if count > 1:
            e, l, s = left(d), min(23.8, width * .8), min(11, length / count * .75)
        else:
            e, l, s = d, length * .86, width * .84
        q = rect(at, e, l, s)
        if not p.buffer(.5).contains(q):
            continue
        across = left(e)
        flat(buf, q, Z["court"] + .02, col)
        z = Z["paint"] + .02
        strip(buf, LineString(q.exterior.coords), .12, z, WHITE)
        if tennis:
            prism(buf, rect(at, across, s + 1, .06), Z["court"], 1.05, (.12, .13, .12))
            for f in (-1, 1):
                strip(buf, LineString([at + e * f * l * .27 - across * s * .38, at + e * f * l * .27 + across * s * .38]), .1, z, WHITE)
        else:
            strip(buf, LineString([at - across * s / 2, at + across * s / 2]), .12, z, WHITE)
            strip(buf, LineString(Point(at).buffer(min(1.8, s / 4)).exterior.coords), .12, z, WHITE)
    return True


def add_walkway_roof(buf, line, solid):
    line = line.simplify(.2)
    for q in as_polys(line.buffer(1.3, cap_style="flat", join_style="mitre").difference(solid)):
        if q.area > 3:
            prism(buf, q.simplify(.05), 2.75, 2.95, (.80, .80, .78), (.72, .74, .74), under=True)
    for at in np.arange(1, line.length, 4.5):
        d, c = heading(line, at), np.asarray(line.interpolate(at).coords[0])
        for f in (-1, 1):
            q = c + left(d) * f * 1.05
            if not solid.contains(Point(q)):
                buf.add_walls(rect(q, d, .14, .14), 0, 2.75, (.60, .60, .58))


class Country:
    def __init__(self, a):
        self.features = f = json.load(gzip.open(a.features, "rt"))
        self.out = a.out
        proj = Proj(*f["origin"])
        marks, kerbs, blocks, outlines, stops, signals, plan = open_data(a.data, proj)
        r = Reader(proj, blocks, a.code)
        r.apply_file(a.pbf, locations=True)
        r.uses.settle(r.buildings, plan)
        r.uses.face(r.buildings, [g for g, x in r.roads if not x["foot"] and x["c"] != "service"])
        for rec, _ in r.buildings:
            rec["cc"] = a.code
        found = []
        for rec, g in with_parts(r.buildings, r.parts):
            for p in as_polys(g):
                p = build.valid(p.simplify(.3))
                if p is not None and p.area > 4:
                    found.append((rec, shapely.orient_polygons(p)))
        found, self.special = landmarks.sort_out(found, r.wheels)
        self.buildings = Layer([(p, rec) for rec, p in build.no_shared_roofs(found)])
        self.middles = shapely.STRtree([p.representative_point() for p, _ in self.buildings.items])
        self.areas = {k: Layer(v) for k, v in r.areas.items()}
        self.land = Layer([(p, None) for p in build.polygons(f["land"])])
        roads, paths = [w for _, w in r.roads if not w["foot"]], [w for _, w in r.roads if w["foot"]]
        below = [(w["g"], w["layer"]) for w in roads + r.rails]
        bridges.raise_ways(roads, "road", below)
        bridges.raise_ways(r.rails, "rail", below)
        spans = [(Point(q), h, w["w"] / 2) for w in roads if w["bridge"] for q, h in zip(w["p"], w["z"])]
        bridges.raise_ways(paths, "foot", below, (shapely.STRtree([q for q, _, _ in spans]), spans))
        up = {True: [], False: []}
        down = {True: [], False: []}
        for w in roads + paths:
            ground, raised = bridges.pieces(w)
            down[w["foot"]] += [(g, w) for g in ground]
            up[w["foot"]] += [(p, z, w["w"] / 2 + (0 if w["foot"] else .5), w) for p, z in raised]
        self.tracks, high_rails = [], []
        for w in r.rails:
            ground, raised = bridges.pieces(w)
            self.tracks += [(g, w) for g in ground]
            high_rails += [(p, z, w["w"] / 2, w) for p, z in raised]
        high = [(LineString(q), float(np.interp(.5, np.linspace(0, 1, len(z)), z))) for p, zs, _, _ in high_rails
                for q, z in ((p[k:k + 2], zs[k:k + 2]) for k in range(len(p) - 1))]
        self.platforms(high)
        self.tracks, self.outlines = Layer(self.tracks), Layer([(g, None) for g in r.outlines])
        self.roads, self.paths = Layer(down[False]), Layer(down[True])
        self.decks = bridges.Decks(up[False] + up[True] + high_rails)
        # Only what is near the part to build
        part = box(*(self.features.get("tiles_m") or self.features["bbox_m"])).buffer(200)
        service = [(g, w) for g, w in down[False] if w["c"] == "service" and g.intersects(part)]
        parks, self.bays = carparks.lay_out(
            [g for g, w in service if w["aisle"]], [g for g, w in service if not w["aisle"]],
            [g for g, _ in r.areas["park"] if g.intersects(part)], [g for g in outlines if g.intersects(part)],
            shapely.union_all([p for p, rec in self.buildings.items if rec["z0"] < 3]),
            [g.buffer(w["w"] / 2 + 1.5) for g, w in down[False] if w["c"] != "service"],
            [g.buffer(w["w"] / 2) for g, w in down[True]])
        self.areas["park"] = Layer([(p, None) for p in as_polys(parks)])
        self.bays = Layer([(LineString(c), None) for row in self.bays for c in carparks.lines(row)])
        self.busy = shapely.union_all([*[g.buffer(w["w"] / 2) for g, w in down[False] if self.decks.tree.query(g, predicate="dwithin", distance=20).size],
                                       *[g.buffer(2.5) for g, _ in self.tracks.items]])
        shapely.prepare(self.busy)
        # A painted line on a flyover: it runs the way the flyover does, on it
        on, flat_ = [], []
        for g, code in marks:
            mid = g.interpolate(.5, normalized=True)
            hit = self.decks.at(mid, heading(g, g.length / 2)) if g.length > .5 else None
            (on if hit and not self.decks.found[hit[1]][3]["foot"] and not self.decks.found[hit[1]][3].get("rail") else flat_).append((g, code) if not hit else (g, (code, hit[1])))
        flat_ = [(g, c if isinstance(c, str) else c[0]) for g, c in flat_]
        self.marks, self.kerbs, self.high_marks = Layer(flat_), Layer(kerbs), Layer(on)
        self.trees, self.rows, self.zebras = (Layer([(g, None) for g in v]) for v in (r.trees, r.rows, r.zebras))
        self.stops, self.pavilions, self.benches = (Layer([(g, None) for g in v]) for v in (stops, r.pavilions, r.benches))
        self.signals = Layer(signals)
        self.glyphs = digits()
        print("detail:", {"buildings": len(found), "blocks": sum(rec["s"] == "block" for rec, _ in r.buildings), "blocks known": len(blocks),
                          "marks": len(marks), "on flyovers": len(on), "raised": len(self.decks.found), "kerbs": len(kerbs), "zebras": len(r.zebras),
                          "bus stops": len(stops), "signals": len(signals)}, flush=True)

    def platforms(self, high):
        """Find the stations a viaduct runs through, and give each the rails in it."""
        tree = shapely.STRtree([g for g, _ in high])
        for p, rec in self.buildings.items:
            if not rec.get("station"):
                continue
            inside = [(high[k][0], high[k][1]) for k in tree.query(p, predicate="intersects") if high[k][1] > 3 and high[k][0].intersection(p).length > 4]
            if sum(g.length for g, _ in inside) > 40:
                merged = shapely.line_merge(shapely.union_all([g for g, _ in inside]))
                rec["u"] = "platforms"
                rec["rails"] = [(g, min(z for q, z in inside if q.distance(g) < .1)) for g in getattr(merged, "geoms", [merged])]

    def tiles(self):
        x0, y0, x1, y1 = self.features.get("tiles_m") or self.features["bbox_m"]
        return [(i, j) for i in range(math.floor(x0 / T), math.ceil(x1 / T)) for j in range(math.floor(y0 / T), math.ceil(y1 / T))
                if len(self.middles.query(box(i * T, j * T, (i + 1) * T, (j + 1) * T), predicate="contains")) >= MIN_BUILDINGS]

    def tile(self, i, j):
        tb = box(i * T, j * T, (i + 1) * T, (j + 1) * T)
        wide = tb.buffer(MARGIN, join_style="mitre")
        bufs = {k: MeshBuf() for k in MATERIALS}
        paint = bufs["paint"]
        A = {k: v.union(wide) for k, v in self.areas.items() if k != "pitch"}
        pitches = [(p, sport) for g, sport in self.areas["pitch"].near(wide) for p in as_polys(g)]
        roads, paths = self.roads.near(wide), self.paths.near(wide)
        marks = self.marks.near(wide)
        houses = self.buildings.near(wide)
        solid = shapely.union_all([p for p, rec in houses if rec["z0"] < 3])
        land = self.land.union(wide)

        # As wide as its lanes, and wide enough for every line painted on it; gaps under 2.4 m close
        asphalt = [g.buffer(r["w"] / 2, cap_style="flat", quad_segs=2) for g, r in roads]
        road = shapely.union_all([*asphalt, *[g.buffer(1.6, quad_segs=1) for g, _ in marks]])
        road = road.buffer(1.2, quad_segs=2).buffer(-1.2, quad_segs=2).difference(solid)
        road = shapely.union_all([road, A["park"].difference(solid)]).simplify(.15).buffer(0)
        major = shapely.union_all([p.buffer(1) for p, (_, r) in zip(asphalt, roads) if r["c"] in MAJOR]).intersection(road)
        hard = shapely.union_all([A["play"], A["pool"], *[p for p, _ in pitches]])
        verge = road.buffer(2.6, quad_segs=2).difference(road)  # the pavement beside a road
        pave = shapely.union_all([*[g.buffer(r["w"] / 2, cap_style="flat", quad_segs=2) for g, r in paths if not r["crossing"]],
                                  A["plaza"], solid.buffer(1.6, join_style="mitre")])
        pave = pave.difference(shapely.union_all([road, hard])).simplify(.15).buffer(0)
        # Open ground in an estate is nearly always grass, but nobody maps it
        estate = A["estate"].difference(A["water"])
        green = shapely.union_all([A["green"], estate]).difference(shapely.union_all([road, pave, hard, solid])).intersection(land)
        green = green.buffer(-.2).buffer(.2).simplify(.2).buffer(0)

        def lay(name, g, z, col=(1, 1, 1)):
            flat(bufs[name], g.intersection(tb), z, col)
        lay("land", land, Z["land"])
        lay("green", green, Z["green"])
        lay("water", A["water"], Z["water"])
        lay("pave", verge.difference(shapely.union_all([A["water"], solid])).intersection(land), Z["pavement"])
        lay("pave", pave, Z["pave"])
        lay("road", road.difference(major), Z["road"])
        lay("road_major", major, Z["road_major"])
        lay("paint", A["play"].difference(solid), Z["court"], (.62, .34, .22))
        lay("paint", A["pool"].buffer(1.2).difference(shapely.union_all([A["pool"], solid])), Z["court"] - .01, (.78, .74, .66))
        lay("paint", A["pool"].difference(solid), Z["court"], (.16, .52, .62))
        # what is small belongs to the tile its middle is in
        mine = lambda g: tb.covers(g.representative_point())
        for p, sport in pitches:
            if mine(p) and not add_court(paint, p, sport):
                flat(bufs["green"], p, Z["road"])
        for g, code in marks:
            if not mine(g):
                continue
            g = g.simplify(.04)
            if code in DASHED:
                on, off, w, col = DASHED[code]
                for s in dashes(g, on, off):
                    strip(paint, s.simplify(.05), w, Z["paint"], col)
            else:
                w, col = SOLID.get(code, (.15, WHITE))
                strip(paint, g, w, Z["paint"], col)
        for g, _ in self.bays.near(tb):
            if mine(g):
                strip(paint, g.simplify(.06), .15, Z["paint"], WHITE)
        for g, (code, n) in self.high_marks.near(tb):
            if mine(g):
                width, col = DASHED[code][2:] if code in DASHED else SOLID.get(code, (.15, WHITE))
                for s in dashes(g, *DASHED[code][:2]) if code in DASHED else [g]:
                    strip(paint, s, width, lambda q, n=n: self.decks.height(n, Point(q)) + .2, col)
        self.decks.draw(bufs, tb, self.busy)
        self.decks.close(bufs, tb, [g for g, _ in self.outlines.near(tb)])
        for g, w in self.tracks.near(tb):
            part = g.intersection(tb)
            for line in getattr(part, "geoms", [part]):
                if line.geom_type == "LineString" and line.length > 1:
                    strip(paint, line, 3.4, Z["court"], bridges.BALLAST)
                    for s in (-.72, .72):
                        rail = line.offset_curve(s)  # falls apart where a track bends sharply
                        for r in getattr(rail, "geoms", [rail]):
                            if r.length > .2:
                                strip(paint, r, .16, Z["paint"], bridges.STEEL)
        for g, _ in self.kerbs.near(tb):
            if mine(g):
                strip(paint, g.simplify(.06), .22, Z["kerb"], (.66, .65, .62))
        for at, _ in self.zebras.near(tb):
            on = min(roads, key=lambda r: r[0].distance(at), default=None)
            if not mine(at) or on is None or on[0].distance(at) > 2:
                continue
            d = heading(on[0], on[0].project(at))
            w = on[1]["w"]
            for q in np.arange(-w / 2 + .4, w / 2, 1.1):
                flat(paint, rect(np.asarray(at.coords[0]) + left(d) * q, d, 3, .55), Z["paint"] + .005, WHITE)
        for g, r in paths:
            if r["roof"]:
                part = g.intersection(tb)
                for line in getattr(part, "geoms", [part]):
                    if line.geom_type == "LineString" and line.length > 3:
                        add_walkway_roof(paint, line, solid)

        for k in self.middles.query(tb, predicate="contains"):
            p, rec = self.buildings.items[k]
            if rec["pavilion"] and max(frame(p)[2:]) < 1.5 * min(frame(p)[2:]):
                c, d, length, width = frame(p)
                fixtures.pavilion(bufs, c, d, max(3.5, (length + width) / 2.24))
            elif rec["s"] == "block":
                add_block(bufs, rec, p, self.glyphs)
            elif rec["s"] == "carpark":
                add_carpark(bufs, rec, p)
            elif rec.get("rails"):
                shapes.platforms(bufs, rec, p, tracks=rec["rails"])
            else:
                add_building(bufs, rec, p, "street")

        for kind, middle, shape_ in self.special:
            if tb.covers(middle):
                landmarks.DRAW[kind](bufs, *shape_)

        stand = self.furnish(bufs, tb, roads, road, solid)

        name = f"street_{i}_{j}.glb"
        info = build.export_tile(bufs, os.path.join(self.out, "tiles", name))
        if not info:
            return None
        entry = {"file": name, "i": i, "j": j, "x": i * T, "y": j * T, "size": T, **info}
        over = [self.decks.areas[n].buffer(1.5) for n in self.decks.tree.query(tb)]
        shells = [x[0] if kind == "dome" else m.buffer(6) for kind, m, x in self.special if m.dwithin(tb, 200)]
        blocked = shapely.union_all([solid.buffer(1.5), road, hard, A["water"], *over, *shells, *stand])
        trees = self.plant(i, j, tb, blocked, solid, A["wood"], estate.intersection(green), roads)
        if trees:
            entry["trees"] = trees
        here = inside(self.features["stops"], i, j, T)
        return {**entry, **({"stops": here} if here else {})}

    def furnish(self, bufs, tb, roads, asphalt, solid):
        """Draw what stands along the streets of a tile; gives the ground to keep free of trees."""
        shapely.prepare(asphalt)
        lines = [g for g, r in roads if r["c"] != "service"]
        at = lambda layer: [g for g, _ in layer.near(tb)]
        # measured from every one near, drawn only by the tile it stands in
        stops = [s for s in fixtures.stops(at(self.stops), lines, asphalt) if not solid.dwithin(Point(s[0]), 1.5)]
        poles = fixtures.signals(self.signals.near(tb), lines, asphalt)
        taken = [*[LineString([c - d * 6, c + d * 6]) for c, d, _ in stops], *[Point(c) for c, _, _ in poles]]
        lamps = [x for x in fixtures.lamps(lines, asphalt, solid, taken) if tb.contains(Point(x[0]))]
        for s in stops:
            fixtures.bus_stop(bufs, *s)
        for s in poles:
            fixtures.signal(bufs, *s)
        for s in lamps:
            fixtures.lamp_post(bufs, *s)
        huts = [p for p in at(self.pavilions) if not solid.dwithin(p, 2) and not asphalt.dwithin(p, 2.5)
                and all(p.distance(s) > 9 for s in taken)]
        seats = [p for p in at(self.benches) if not solid.contains(p) and not asphalt.contains(p) and all(p.distance(h) > 4 for h in huts)]
        for p in huts:
            fixtures.pavilion(bufs, np.array(p.coords[0]))
        for p in seats:
            fixtures.bench(bufs, np.array(p.coords[0]))
        for g, kind in self.areas["play"].near(tb):
            for p in as_polys(g):
                c, d, length, width = frame(p)
                if tb.contains(Point(c)) and p.contains(Point(c)) and width > 4 and not solid.dwithin(Point(c), 2):
                    (fixtures.fitness if kind == "fitness_station" else fixtures.playground)(bufs, c, d, min(length, 16))
        return [*[g.buffer(5) for g in taken], *[Point(c).buffer(2.5) for c, _ in lamps], *[p.buffer(5) for p in huts], *[p.buffer(2) for p in seats]]

    def plant(self, i, j, tb, blocked, solid, wood, lawn, roads):
        rnd = random.Random(i * 92821 ^ j * 68917)
        out = []
        shapely.prepare(blocked)

        def put(x, y, small, big):
            q = Point(x, y)
            if tb.contains(q) and not blocked.contains(q):
                out.append([round(x, 1), round(y, 1), round(rnd.uniform(small, big), 2)])

        def scatter(g, each, small, big, clear=0):
            for p in as_polys(g.intersection(tb)):
                shapely.prepare(p)
                x0, y0, x1, y1 = p.bounds
                for _ in range(int((x1 - x0) * (y1 - y0) / each)):
                    q = Point(rnd.uniform(x0, x1), rnd.uniform(y0, y1))
                    if p.contains(q) and not (clear and solid.dwithin(q, clear)):
                        put(q.x, q.y, small, big)

        for g, _ in self.trees.near(tb):
            put(g.x, g.y, .8, 1.25)
        for g, _ in self.rows.near(tb):
            for at in np.arange(3, g.length, 9):
                put(*g.interpolate(at).coords[0], .8, 1.25)
        scatter(wood, 85, .8, 1.4)
        scatter(lawn, 170, .7, 1.3, clear=4)
        for g, r in roads:
            if r["c"] in build.STREET_TREE_ROADS:
                for f in (-1, 1):
                    edge = g.offset_curve(f * (r["w"] / 2 + 3.4))
                    for at in np.arange(6, edge.length, 12):
                        put(*edge.interpolate(at).coords[0], .95, 1.5)
        return out


def work(ij):
    try:
        return country.tile(*ij)
    except Exception as e:
        raise RuntimeError(f"street tile {ij} failed") from e


def main():
    global country
    ap = argparse.ArgumentParser()
    ap.add_argument("pbf")
    ap.add_argument("--features", required=True)
    ap.add_argument("--data", required=True)
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--code", default="SG")
    ap.add_argument("--jobs", type=int, default=os.cpu_count())
    ap.add_argument("--tiles", nargs=4, type=int, metavar=("I0", "J0", "I1", "J1"), help="only these, for a trial")
    a = ap.parse_args()
    os.makedirs(os.path.join(a.out, "tiles"), exist_ok=True)
    t = time.time()
    country = Country(a)
    todo = country.tiles()
    if a.tiles:
        i0, j0, i1, j1 = a.tiles
        todo = [(i, j) for i, j in todo if i0 <= i <= i1 and j0 <= j <= j1]
    build.bpy.ops.wm.read_factory_settings(use_empty=True)
    logging.disable(logging.INFO)
    if a.jobs > 1:  # the workers share what was read
        with multiprocessing.get_context("fork").Pool(a.jobs, maxtasksperchild=60) as pool:
            tiles = pool.map(work, todo, chunksize=4)
    else:
        tiles = [work(x) for x in todo]
    tiles = [x for x in tiles if x]
    json.dump({"lod": "street", "tile": T, "block": LODS["street"]["block"], "tiles": tiles},
              open(os.path.join(a.out, "street.json"), "w"), separators=(",", ":"))
    print(f"street: {len(tiles)} tiles, {sum(x['bytes'] for x in tiles) / 1e6:.1f} MB, {time.time() - t:.0f}s", flush=True)


if __name__ == "__main__":
    main()
