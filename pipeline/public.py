"""Shapes for the buildings a town shares: community clubs, police and fire stations, schools, hospitals, libraries, markets, courts.

As in shapes.py each is the plain, usual form of such a building, drawn from its footprint, height and name; not a copy of the
real one. What tells them apart from afar is their outline and colour; from near by, their name on the wall.
"""
import json
import math
import os

import numpy as np
import shapely
from shapely.geometry import Polygon

from buildings import FLAT_ROOF, STEEL_POST, TILE_ROOF, add_building, hex_rgb, prism, seed, standing
from mesh import MeshBuf
from shapes import CREAM, DARK, GLASS, STONE, WHITE, Frame, base, gable, hip, lathe, openings, polys, vault

NAVY, RED, LETTER = (.07, .17, .42), (.74, .13, .10), (.97, .96, .92)
BRIGHT = [((.89, .36, .16), (.96, .73, .20)), ((.05, .53, .56), (.96, .66, .16)), ((.78, .16, .20), (.95, .55, .15)), ((.13, .42, .70), (.55, .75, .25))]
METAL = [(.24, .42, .38), (.30, .42, .56), (.62, .31, .22), (.45, .48, .50)]
# schools with open corridors: where it is warm all year
WARM = {"SG", "MY", "ID", "BN", "TH", "PH", "VN", "KH", "LA", "MM", "HK", "MO", "TW", "IN", "LK", "BD", "MV", "TL", "PG", "FJ", "NG", "GH", "KE", "TZ", "UG"}
# the word on every police station, whatever its name is
POLICE = {"MY": "POLIS", "ID": "POLISI", "SE": "POLIS", "TR": "POLIS", "FI": "POLIISI", "EE": "POLITSEI", "DK": "POLITI", "NO": "POLITI", "NL": "POLITIE",
          "DE": "POLIZEI", "AT": "POLIZEI", "CH": "POLIZEI", "LI": "POLIZEI", "IT": "POLIZIA", "SM": "POLIZIA", "PL": "POLICJA", "CZ": "POLICIE", "HR": "POLICIJA",
          "SI": "POLICIJA", "LT": "POLICIJA", "LV": "POLICIJA", "BA": "POLICIJA", "ME": "POLICIJA", "RS": "POLICIJA", "PT": "POLICIA", "BR": "POLICIA", "AO": "POLICIA",
          "MZ": "POLICIA", "SK": "POLICIA", "RO": "POLITIA", "MD": "POLITIA", "HU": "RENDORSEG", "AL": "POLICIA", "PH": "POLICE",
          **dict.fromkeys(("ES", "MX", "AR", "CL", "CO", "PE", "VE", "EC", "BO", "PY", "UY", "CR", "PA", "GT", "HN", "SV", "NI", "CU", "DO", "PR", "GQ"), "POLICIA")}

_letters = None


def letters():
    global _letters
    if _letters is None:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "letters.json")) as f:
            _letters = {}
            for k, v in json.load(f).items():
                face = MeshBuf()
                for q in v["p"]:
                    face.add_poly(shapely.orient_polygons(Polygon(q[0], q[1:])), 0)
                _letters[k] = v["w"], [(x, y) for x, y, _ in face.v], face.f
    return _letters


def wide(text):
    return sum(letters()[c][0] for c in text)


def lines(text):
    """The text on two lines, cut where they come out most alike."""
    words = text.split(" ")
    cut = min(range(1, len(words)), key=lambda k: max(wide(" ".join(words[:k])), wide(" ".join(words[k:])))) if len(words) > 1 else 1
    return [" ".join(words[:cut]), " ".join(words[cut:])] if len(words) > 1 else [text]


class Wall:
    """One straight side of a footprint, seen from outside: a point `t` metres along it, d along it, n away from it."""

    def __init__(self, a, b):
        self.a, self.len = a, float(np.linalg.norm(b - a))
        self.d = (b - a) / self.len
        self.n = np.array([self.d[1], -self.d[0]])

    def at(self, t):
        return self.a + self.d * t

    def slab(self, buf, t0, t1, z0, z1, deep, col):
        standing(buf, self.at((t0 + t1) / 2), self.d, self.n, t1 - t0, deep, z0, z1, col)


def walls(p, least=4):
    """The sides of a footprint, the longest first."""
    e = np.asarray(shapely.orient_polygons(p).exterior.coords)
    return sorted((Wall(a, b) for a, b in zip(e[:-1], e[1:]) if np.linalg.norm(b - a) > least), key=lambda w: -w.len)


def back(w, p):
    """How far a side stands behind the foremost point that way."""
    return float((np.asarray(p.exterior.coords) @ w.n).max() - w.a @ w.n)


def fronts(p, b, long=.35):
    """The side that looks at the street, and the longest that looks the other way: a building has its name on both. The more
    `long`, the more its length counts."""
    w = walls(p, 6)
    if not w:
        return []
    way = np.asarray(b.get("way") or w[0].n)
    first = max(w, key=lambda q: q.len * (max(0, q.n @ way) + long) * (.6 if back(q, p) > 3 else 1))
    return [first] + [q for q in w if q.n @ first.n < -.8 and q.len > .4 * first.len][:1]


def sign(bufs, w, text, z, size, board=None, col=LETTER, out=.12, room=.86, least=.55):
    """A name on a wall, letters `size` high from z up (two lines where one would come out small). Gives the height it takes."""
    if not text or any(c not in letters() for c in text):
        return 0
    rows = [text]
    fit = lambda rows: min(size, room * w.len / max(map(wide, rows)))
    if fit(rows) < .62 * size and " " in text:
        rows = lines(text)
    s = fit(rows)
    if s < least:
        return 0
    high = s * (1.15 * len(rows) + .35)
    if board:
        half = max(map(wide, rows)) * s / 2 + s * .5
        x0, x1, z0 = w.len / 2 - half, w.len / 2 + half, z - .4 * s
        w.slab(bufs["wall_plain"], x0, x1, z0, z0 + high, out, board)
        a, c = w.at(x0) - w.n * .1, w.at(x1) - w.n * .1  # its back, seen over the roof
        bufs["wall_plain"].add_faces([(*c, z0), (*a, z0), (*a, z0 + high), (*c, z0 + high)], [(0, 1, 2, 3)], board)
        out += .03
    for k, row in enumerate(rows):
        x = w.len / 2 - wide(row) * s / 2
        y = z + (len(rows) - 1 - k) * 1.15 * s
        for c in row:
            step, v, f = letters()[c]
            bufs["lamp"].add_faces([(*(w.at(x + vx * s) + w.n * out), y + vy * s) for vx, vy in v], f, col)
            x += step * s
    return high


def band(bufs, p, z0, z1, col, out=.12):
    """A coloured strip round the whole building."""
    q = shapely.orient_polygons(p.buffer(out, join_style="mitre"))
    if q.geom_type == "Polygon":
        q = Polygon(q.exterior)
        bufs["wall_plain"].add_walls(shapely.orient_polygons(q), z0, z1, col)
        bufs["wall_plain"].add_poly(shapely.orient_polygons(q), z0, col, down=True)


def brim(bufs, p, z, out, thick, col):
    """A flat roof that reaches out over the walls."""
    q = p.buffer(out, join_style="mitre", mitre_limit=2)
    for q in polys(q):
        prism(bufs["wall_plain"], Polygon(q.exterior), z, z + thick, col, FLAT_ROOF[1], under=True)


def porch(bufs, w, wide_, deep, z, col, far=False):
    """A roof over the entrance, on posts, in the middle of a side."""
    wide_ = min(wide_, w.len * .7)
    a, b = w.len / 2 - wide_ / 2, w.len / 2 + wide_ / 2
    w.slab(bufs["wall_plain"], a, b, z, z + .7, deep, col)
    if not far:
        for t in (a + .5, b - .5):
            c = w.at(t) + w.n * (deep - .5)
            lathe(bufs["wall_plain"], c, [(.2, 0), (.2, z)], WHITE, 6, close=False)


def upper(bufs, p, z, h, wall, far):
    """Storeys on columns over a set-back ground floor with its shops and doors lit."""
    p = shapely.orient_polygons(p)
    inner = p.buffer(-1.8, join_style="mitre")
    if far or p.area < 300 or inner.geom_type != "Polygon" or h - z < 2.5:
        base(bufs, {}, p, h, wall, far, "wall_civic")
        return
    bufs["wall_civic"].add_walls(shapely.orient_polygons(inner), 0, z, wall)
    bufs["wall_civic"].add_walls(p, z, h, wall)
    bufs["roof"].add_poly(p, z, tuple(c * .8 for c in wall), down=True)
    bufs["roof"].add_poly(p, h - .5, FLAT_ROOF[1])
    for q in polys(p.difference(p.buffer(-.3, join_style="mitre"))):
        q = shapely.orient_polygons(q)
        bufs["roof"].add_poly(q, h, wall)
    left = 60
    for w in walls(p, 5):
        m = max(1, round(w.len / 7))
        for k in range(m + 1):
            if left > 0:
                c = w.at(min(max(w.len * k / m, .5), w.len - .5)) - w.n * .5
                lathe(bufs["wall_plain"], c, [(.32, 0), (.32, z)], WHITE, 6, close=False)
                left -= 1


def tint(b, rnd, some):
    return hex_rgb(b["c"]) if b.get("c") else rnd.choice(some)


def on_every_side(bufs, p, text, z, size, out):
    """Once for each way the building looks."""
    done = []
    for w in sorted(walls(p, 7), key=lambda w: -w.len * (.4 if back(w, p) > 3 else 1)):
        if all(w.n @ n < .8 for n in done) and len(done) < 5:
            done.append(w.n)
            sign(bufs, w, text, z, size, out=out, room=.8)


# --- the buildings ---

def community(bufs, b, p, far=False):
    """A community club: storeys on columns, a screen of bright fins, a hall with an arched roof on top, its name over the door.
    A small one is a village hall: one room under a pitched roof, with a porch."""
    rnd, f = seed(p), Frame(p)
    wall = tint(b, rnd, [WHITE, WHITE, CREAM])
    one, two = BRIGHT[seed(p).randrange(len(BRIGHT))]
    n = b.get("n") or 0
    if p.area < 520 and n < 2.5 and b["h"] < 11:
        h = min(max(b["h"] * .62, 3), 5.5)
        base(bufs, b, p, h, wall, far)
        if not far:
            for w in walls(p, 4):
                openings(bufs["wall_plain"], w.at(0), w.at(w.len), .9, min(h - .5, 2.5), 1.3, 2.9, DARK, "flat", WHITE)
        gable(bufs["roof_pitched"], bufs["wall_plain"], f, -f.l / 2, f.l / 2, -f.w / 2, f.w / 2, h, h + min(.36 * f.w, 4.5), rnd.choice(TILE_ROOF), wall)
        for w in fronts(p, b)[:1]:
            porch(bufs, w, 5, 2.2, 2.7, one, far)
            if not far:
                sign(bufs, w, b.get("t"), 3.7 if h > 4.6 else h - .8, .7)
        return
    h, z = max(b["h"], 7.5), 4.2
    upper(bufs, p, z, h, wall, far)
    brim(bufs, p, h, 1.2, .55, WHITE)
    side = rnd.choice((-1, 1))
    x0, x1 = sorted((side * f.l / 2, side * f.l * .08))  # the hall takes one end
    if f.w > 9 and x1 - x0 > 9:
        y = f.w / 2 - .5
        f.box(bufs["wall_plain"], x0 + .5, x1, -y, y, h + .5, h + 4, wall)
        vault(bufs["roof_pitched"], f, x0 - .8, x1 + 1, -y - .9, y + .9, h + 3.8, min(.1 * f.w, 3.4), (.83, .85, .86), far)
        f.box(bufs["wall_plain"], x0 + .4, x1 + .1, -y - .1, y + .1, h + 1.6, h + 2.5, one)
    for i, w in enumerate(walls(p, 9)[:4]):
        # a screen of fins over a third of the side; the sides take the end that is not the entrance's
        long = w.len * (.3 if i < 2 else .5)
        a = .8 if (i + (side > 0)) % 2 else w.len - long - .8
        if far:
            w.slab(bufs["wall_plain"], a, a + long, z, h - .3, .35, one)
            continue
        w.slab(bufs["wall_plain"], a, a + long, z, z + .5, .9, two)
        w.slab(bufs["wall_plain"], a, a + long, h - .7, h - .2, .9, two)
        m = min(26, max(4, int(long / 1.1)))
        for k in range(m):
            t = a + long * (k + .5) / m
            w.slab(bufs["wall_plain"], t - .17, t + .17, z + .5, h - .7, .75, (one, one, two)[k % 3])
    for i, w in enumerate(fronts(p, b)):
        if not i:
            porch(bufs, w, 13, 4.5, 3.9, one, far)
        if not far:
            sign(bufs, w, b.get("t"), h + .35, 2.1, board=one, out=1.45, room=.8)


def police(bufs, b, p, far=False):
    """White with bands of police blue, the word in lit letters on every side, a stair tower and a radio mast. A headquarters is an
    office tower with the same bands."""
    f = Frame(p)
    wall, text = hex_rgb(b["c"]) if b.get("c") else (.92, .93, .94), POLICE.get(b.get("cc"), "POLICE")
    h = max(b["h"], 6.5)
    tall = h > 27
    base(bufs, b, p, h, wall if not tall else (.62, .70, .76), far, "wall_tower" if tall else "wall_civic")
    size = min(max(h * .11, 1.5), 4.2)
    low = h - size * 1.75
    band(bufs, p, low, h + .5, NAVY)
    if not tall:
        band(bufs, p, 3.5, 4.2, NAVY, .1)
        band(bufs, p, 3.2, 3.5, WHITE, .14)
    s = min(6.5, f.w * .42, f.l * .3)
    x, y = f.l / 2 - s / 2, f.w / 2 - s / 2
    up = h + (3.8 if not tall else 6)
    if s > 2:
        f.box(bufs["wall_plain"], x - s / 2, x + s / 2, y - s / 2, y + s / 2, h - .2, up, WHITE, FLAT_ROOF[1])
        f.box(bufs["wall_plain"], x - s / 2 - .1, x + s / 2 + .1, y - s / 2 - .1, y + s / 2 + .1, up - 1.1, up - .3, NAVY)
        c = f.at(x, y)
        lathe(bufs["wall_plain"], c, [(.22, up), (.07, up + 9)], STEEL_POST, 5)
        for k, r in ((5.2, 1.1), (6.8, .8), (8, .5)):
            f.box(bufs["wall_plain"], x - r, x + r, y - .06, y + .06, up + k, up + k + .12, STEEL_POST)
    if far:
        return
    on_every_side(bufs, p, text, low + size * .52, size, .18)
    for i, w in enumerate(fronts(p, b)):
        if not i:
            porch(bufs, w, 9, 3.4, 3.3, NAVY)
            for k in (-1, 0, 1):  # flags stand before it
                c = w.at(w.len * .86 + k * 1.6) + w.n * 3.2
                lathe(bufs["wall_plain"], c, [(.07, 0), (.05, 9)], STEEL_POST, 5, close=False)
        name = b.get("t") or ""
        if name != text and h > 7:
            sign(bufs, w, name, 4.75, 1.0, board=NAVY, out=.2, room=.7)


def fire(bufs, b, p, far=False):
    """A row of tall red doors for the engines, a floor of rooms over them, and the tower where the crew train."""
    rnd, f = seed(p), Frame(p)
    wall = tint(b, rnd, [WHITE, CREAM])
    h = max(b["h"], 7)
    base(bufs, b, p, h, wall, far, "wall_plain")
    band(bufs, p, h - .9, h + .4, RED)
    s = min(5.5, f.w * .4)
    x, y = -f.l / 2 + s / 2, -f.w / 2 + s / 2
    top = h + 9
    f.box(bufs["wall_plain"], x - s / 2, x + s / 2, y - s / 2, y + s / 2, h - .3, top, wall, FLAT_ROOF[1])
    f.box(bufs["wall_plain"], x - s / 2 - .15, x + s / 2 + .15, y - s / 2 - .15, y + s / 2 + .15, top - 1, top + .3, RED)
    q = [f.at(x + a * s / 2, y + e * s / 2) for a, e in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    both = fronts(p, b, 1)
    for w in walls(p, 5)[:20]:
        engines = any(np.allclose(w.a, k.a) for k in both)
        if engines:
            m = max(1, min(9, int(w.len * .8 // 5.2)))
            a, c = w.len / 2 - m * 2.6, w.len / 2 + m * 2.6
            openings(bufs["wall_plain"], w.at(a), w.at(c), 0, 4.5, 4, 5.19, RED, "flat", WHITE)
            if not far:
                for z in (1.5, 3):  # the leaves of a rolling door
                    openings(bufs["wall_plain"], w.at(a), w.at(c), z, z + .1, 4, 5.19, (.55, .09, .07), "flat", out=.09)
                openings(bufs["wall_plain"], w.at(a), w.at(c), 3.3, 4, 3.2, 5.19, GLASS, "flat", out=.1)
        elif not far:
            openings(bufs["wall_plain"], w.at(0), w.at(w.len), 1, 2.5, 1.5, 3.4, DARK, "flat", WHITE)
        if not far:
            for z in np.arange(6.1, h - 2.3, 3.3):
                openings(bufs["wall_plain"], w.at(0), w.at(w.len), z, z + 1.4, 1.7, 3, DARK, "flat", WHITE)
    if far:
        return
    for k in range(4):
        for z in np.arange(h + 1, top - 2.5, 2.8):
            openings(bufs["wall_plain"], q[k], q[(k + 1) % 4], z, z + 1.5, 1.5, s * .9, DARK, "flat")
    for w in both:
        sign(bufs, w, b.get("t") or ("FIRE STATION" if b.get("cc") in ("SG", "GB", "IE", "US", "CA", "AU", "NZ", "HK", "IN") else None), h + .7, 1.5, board=RED, out=.3, room=.7)


def hospital(bufs, b, p, far=False):
    """Long white floors with a sun shade over each, a coloured lift tower, a wide porch, and a place for helicopters if it is tall."""
    rnd, f = seed(p), Frame(p)
    wall, core = hex_rgb(b["c"]) if b.get("c") else (.94, .95, .94), rnd.choice([(.10, .50, .52), (.16, .42, .62), (.36, .58, .34)])
    h = max(b["h"], 6)
    base(bufs, b, p, h, wall, far, "wall_civic")
    if not far:
        q = p.buffer(.8, join_style="mitre", mitre_limit=2)
        step = 3.6 if h < 45 else 7.2
        if q.geom_type == "Polygon" and len(q.exterior.coords) < 60:
            q = Polygon(q.exterior)
            for z in np.arange(4, h - 1.5, step):
                prism(bufs["wall_plain"], q, z, z + .22, WHITE, under=True)
    s = min(8, f.w * .5)
    x = rnd.choice((-1, 1)) * f.l * .22
    f.box(bufs["wall_plain"], x - s / 2, x + s / 2, -f.w / 2 - 1, f.w / 2 + 1, 0, h + 3.6, core, FLAT_ROOF[1])
    if h > 24 and f.w > 17 and p.area > 900:
        at = f.at(-x if f.l > 44 else -math.copysign(f.l / 2 - 9, x), 0)
        lathe(bufs["wall_plain"], at, [(2.5, h - .6), (8.4, h + 2.4), (8.4, h + 2.8)], [WHITE, WHITE, (.36, .40, .42)], 8 if far else 16)
        if not far:  # a ring and an H, as everywhere
            ring = np.array([(math.cos(a), math.sin(a)) for a in np.arange(24) * math.pi / 12])
            v = [(*(at + r * k), h + 2.84) for k in (6.3, 6.9) for r in ring]
            bufs["wall_plain"].add_faces(v, [(24 + i, 24 + (i + 1) % 24, (i + 1) % 24, i) for i in range(24)], WHITE)
            for x0, x1, y0, y1 in ((-2.2, -1.3, -3, 3), (1.3, 2.2, -3, 3), (-1.3, 1.3, -.5, .5)):
                bufs["wall_plain"].add_faces([(*(at + f.d * a + f.n * c), h + 2.86) for a, c in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))], [(0, 1, 2, 3)], WHITE)
    for i, w in enumerate(fronts(p, b)):
        if not i:
            porch(bufs, w, 16, 6, 4, core, far)
        if not far:
            sign(bufs, w, b.get("t"), h + .5, min(max(h * .07, 1.5), 2.8), board=core, out=1.1, room=.8)


def school(bufs, b, p, far=False):
    """Rows of classrooms with an open corridor along each floor where it is warm, painted end walls, and a light metal roof."""
    rnd, f = seed(p), Frame(p)
    look = seed(shapely.Point(*b["at"])) if b.get("at") else rnd  # the buildings of one school look alike
    one, two = look.choice(BRIGHT)
    roof = look.choice(METAL)
    wall = hex_rgb(b["c"]) if b.get("c") else look.choice([WHITE, CREAM])
    h = max(b["h"], 4)
    p = shapely.orient_polygons(p)
    slab = p.area > .8 * p.minimum_rotated_rectangle.area and f.w < 24
    open_ = b.get("cc") in WARM and "wall_corridor" in bufs and h > 8
    way = rnd.choice((-1, 1))
    for ring in [p.exterior, *p.interiors]:
        c = np.asarray(ring.simplify(.2).coords)
        for a, e in zip(c[:-1], c[1:]):
            if np.linalg.norm(e - a) < .05:
                continue
            w = Wall(a, e)
            end = w.len < 24 and abs(w.n @ f.d) > .8 and f.l > 1.7 * f.w
            name = "wall_plain" if end else "wall_corridor" if open_ and w.len > 12 and (w.n @ f.n) * way > .5 else "wall_civic"
            bufs[name].add_faces([(*a, 0), (*e, 0), (*e, h), (*a, h)], [(0, 1, 2, 3)], one if end else wall)
            if end and not far:
                w.slab(bufs["wall_plain"], w.len * .5 - .9, w.len * .5 + .9, 3.4, h - .8, .25, two)
    bufs["roof"].add_poly(p, h, FLAT_ROOF[1])
    if slab:
        gable(bufs["roof_pitched"], bufs["wall_plain"], f, -f.l / 2, f.l / 2, -f.w / 2, f.w / 2, h + .35, h + .35 + .17 * f.w, roof, wall, over=1)
    else:
        band(bufs, p, h - .5, h + .8, two)
    for i, w in enumerate(fronts(p, b)):
        if b.get("t") and not i:
            porch(bufs, w, 9, 3.5, 3.4, one, far)
        if not far:
            sign(bufs, w, b.get("t"), h - 2.1, 1.5, board=one, out=.9, room=.75)


def library(bufs, b, p, far=False):
    """Glass from floor to roof behind slender white fins, under a roof that reaches far out."""
    h = max(b["h"], 7)
    if h > 40:
        return named(bufs, b, p, far)
    base(bufs, b, p, h, (.55, .66, .68), far, "wall_tower")
    brim(bufs, p, h, 1.8, .8, WHITE)
    band(bufs, p, 4, 4.5, WHITE, .25)
    if not far:
        left = 90
        for w in walls(p, 6):
            m = min(left, int(w.len / 1.6))
            left -= max(m, 0)
            for k in range(m):
                t = w.len * (k + .5) / m
                w.slab(bufs["wall_plain"], t - .1, t + .1, 4.5, h, .9, WHITE)
    for i, w in enumerate(fronts(p, b)):
        if not i:
            porch(bufs, w, 9, 3.6, 3.7, (.90, .42, .20), far)
        if not far:
            sign(bufs, w, b.get("t"), h + 1.3, 1.6, board=(.90, .42, .20), out=1.9, room=.75)


def market(bufs, b, p, far=False):
    """A market or hawker centre: stalls in the open under wide roofs, each with a raised ridge that lets the heat out."""
    rnd, f = seed(p), Frame(p)
    roof = hex_rgb(b["rc"]) if b.get("rc") else rnd.choice([*TILE_ROOF[:3], METAL[0], METAL[1]])
    eave = min(max(b["h"] * .6, 4.2), 6)
    p = shapely.orient_polygons(p)
    inner = p.buffer(-3, join_style="mitre")
    for q in polys(inner):  # the stalls
        bufs["wall_civic"].add_walls(shapely.orient_polygons(q), 0, 3, CREAM)
        bufs["roof"].add_poly(shapely.orient_polygons(q), 3, FLAT_ROOF[2])
    prism(bufs["wall_plain"], Polygon(p.exterior) if not p.interiors else p, eave - .4, eave, WHITE, FLAT_ROOF[1], under=True)
    left = 50
    for w in walls(p, 5):
        m = max(1, round(w.len / 6))
        for k in range(m):
            if left > 0 and not far:
                lathe(bufs["wall_plain"], w.at(w.len * (k + .5) / m) - w.n * .5, [(.22, 0), (.22, eave - .4)], WHITE, 6, close=False)
                left -= 1
    m = max(1, round(f.w / 17))
    for k in range(m):
        y0, y1 = -f.w / 2 + f.w * k / m, -f.w / 2 + f.w * (k + 1) / m
        half = (y1 - y0) / 2
        rise = min(.42 * half, 4)
        x = f.l / 2
        gable(bufs["roof_pitched"], bufs["wall_plain"], f, -x, x, y0, y1, eave, eave + rise, roof, WHITE, over=.8)
        y, r = (y0 + y1) / 2, half * .3
        if half > 3 and f.l > 12:
            z = eave + rise * .72
            f.box(bufs["wall_dark"], -x * .86, x * .86, y - r, y + r, z, z + 1.3, DARK)
            gable(bufs["roof_pitched"], bufs["wall_plain"], f, -x * .88, x * .88, y - r, y + r, z + 1.3, z + 1.3 + r * .42, roof, WHITE, over=.6)
    if not far:
        for w in fronts(p, b):
            sign(bufs, w, b.get("t"), eave - .55, 1.35, board=(.62, .20, .14), out=1.05, room=.75)


def court(bufs, b, p, far=False):
    """A court or town hall: stone, with columns under a gable before the entrance. A tall one of our time has only its name."""
    h = max(b["h"], 7)
    if h > 24 or (b.get("n") or 0) > 5:
        return named(bufs, b, p, far)
    rnd, f = seed(p), Frame(p)
    wall = tint(b, rnd, [STONE, CREAM, WHITE])
    trim = tuple(min(1, c * 1.12) for c in wall)
    base(bufs, b, p, h, wall, far, "wall_civic")
    band(bufs, p, h - .9, h + .5, trim, .4)
    for i, w in enumerate(fronts(p, b)[:1]):
        half = min(max(w.len * .2, 4), 11)
        g = Frame.__new__(Frame)
        g.d, g.n = w.n, np.array([-w.n[1], w.n[0]])
        g.c = w.at(w.len / 2)
        deep, top = 4.2, h * .86
        g.box(bufs["wall_plain"], -.2, deep, -half, half, 0, .8, trim)
        g.box(bufs["wall_plain"], -.2, deep + 1.2, -half - .4, half + .4, 0, .4, trim)
        g.box(bufs["wall_plain"], -.2, deep, -half, half, top - 1, top, trim)
        gable(bufs["roof_pitched"], bufs["wall_plain"], g, -.2, deep, -half, half, top, top + half * .42, tuple(c * .8 for c in wall), trim, over=.3)
        m = 2 * max(2, round(half / 1.9))
        r = min(.55, half / m * .5)
        for k in range(m):
            y = -half + 1 + (2 * half - 2) * k / (m - 1)
            lathe(bufs["wall_plain"], g.at(deep - .8, y), [(r * 1.35, .8), (r, 1.2), (r * .86, top - 1.5), (r * 1.4, top - 1)], trim, 5 if far else 10, close=False)
        if not far:
            openings(bufs["wall_plain"], w.at(w.len / 2 - 1.5), w.at(w.len / 2 + 1.5), .8, min(4.4, top - 2), 2, 2.9, DARK, "flat", trim)
            face = Wall(g.at(deep, -half), g.at(deep, half))
            sign(bufs, face, b.get("t"), top - .82, .66, col=(.25, .21, .16), out=.04, room=.92, least=.3)


def named(bufs, b, p, far=False):
    """The usual building of its kind, with its name at the top. `mark`: a police headquarters mapped in parts gets its bands."""
    b = {**b, "h": b["h"] or 12.0}
    add_building(bufs, {k: v for k, v in b.items() if k != "u"}, p, "area" if far else "street")
    if not far:
        h = b["h"]
        size = min(max(h * .06, 1.2), 3.6)
        if b.get("mark") == "police":
            band(bufs, p, h - size * 1.75, h + 1.2, NAVY)
            broad = max((w.len for w in walls(p)), default=0) > 24
            on_every_side(bufs, p, broad and b.get("t") or POLICE.get(b.get("cc"), "POLICE"), h - size * 1.3, size, .18)
            return
        for w in fronts(p, b):
            sign(bufs, w, b.get("t"), h - size * 1.5 if h - b["z0"] > 9 else h - size * .9, size, board=(.17, .21, .27), out=.75, room=.8)


def smooth(draw):
    """Without the small jogs of a traced outline: what hangs on a wall must not sink into it."""
    def drawn(bufs, b, p, far=False):
        q = p.simplify(.5)
        draw(bufs, b, shapely.orient_polygons(q if q.is_valid and q.geom_type == "Polygon" and q.area > .8 * p.area else p), far)
    return drawn


DRAW = {"community": community, "police": police, "fire": fire, "hospital": hospital, "clinic": hospital, "school": school, "library": library,
        "market": market, "court": court, "named": named}
DRAW = {k: smooth(f) for k, f in DRAW.items()}
