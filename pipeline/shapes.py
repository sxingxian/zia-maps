"""Shapes for buildings that a box with windows cannot show: places of worship, stadiums, halls, stations, towers.

Each follows from what is mapped (footprint, height, faith, country) and is the plain, usual form of such a building there,
not a copy of the real one. Every shape is `f(bufs, b, p, far)`: b the building record, p its footprint; `far` for the
levels seen from a distance, with few faces.
"""
import math

import numpy as np
import shapely
from shapely.geometry import Polygon

from buildings import FLAT_ROOF, STEEL_POST, TILE_ROOF, hex_rgb, prism, seed
from landmarks import bar

WHITE, CREAM, STONE, BRICK, WOOD = (.93, .92, .89), (.90, .86, .76), (.74, .71, .65), (.60, .36, .28), (.42, .30, .21)
DARK, GLASS, GOLD, SLATE = (.13, .15, .18), (.42, .55, .60), (.80, .62, .26), (.34, .36, .39)
FAITH_ROOF = {"chinese": [(.78, .46, .20), (.24, .42, .33), (.62, .29, .20)], "japanese": [(.30, .32, .33), (.27, .29, .31), (.33, .43, .38)],
              "wat": [(.76, .36, .17), (.70, .30, .16)]}


def polys(g):
    return [q for q in getattr(g, "geoms", [g]) if q.geom_type == "Polygon" and q.area > 1]


class Frame:
    """The largest upright rectangle inside a footprint, and places measured from its middle: x along it, y across."""

    def __init__(self, p, turn=False):
        q = np.asarray(p.minimum_rotated_rectangle.exterior.coords[:3])
        e = np.asarray(p.exterior.coords)
        long = max(zip(e[:-1], e[1:]), key=lambda s: np.linalg.norm(s[1] - s[0]))
        best = None
        for v in (q[1] - q[0], long[1] - long[0]):
            d = v / max(np.linalg.norm(v), 1e-6)
            r = largest(p, d)
            if r and (best is None or r[0] > best[0] * 1.02):
                best = (*r, d)
        if best is None:  # a sliver
            c = np.asarray(p.representative_point().coords[0])
            best = (0, c, max(1, math.sqrt(p.area)), max(1, math.sqrt(p.area)), (q[1] - q[0]) / max(np.linalg.norm(q[1] - q[0]), 1e-6))
        _, self.c, l, w, d = best
        if l < w or turn and l < 1.15 * w:
            l, w, d = w, l, np.array([-d[1], d[0]])
        self.l, self.w, self.d, self.n = l, w, d, np.array([-d[1], d[0]])

    def face(self, way):
        """Turn round, so that +x points most nearly `way`."""
        if self.d @ np.asarray(way) < 0:
            self.d, self.n = -self.d, -self.n
        return self

    def at(self, x, y):
        return self.c + self.d * x + self.n * y

    def pts(self, xyz):
        return [(*self.at(x, y), z) for x, y, z in xyz]

    def rect(self, x0, x1, y0, y1):
        return Polygon([self.at(x0, y0), self.at(x1, y0), self.at(x1, y1), self.at(x0, y1)])

    def box(self, buf, x0, x1, y0, y1, z0, z1, col, top=None):
        prism(buf, self.rect(x0, x1, y0, y1), z0, z1, col, top)


def largest(p, d, cells=44, least=0):
    """(area, middle, length along d, width) of the largest rectangle along d inside p, at least `least` long."""
    n = np.array([-d[1], d[0]])
    e = np.asarray(p.exterior.coords)
    u, v = e @ d, e @ n
    step = max(.35, max(np.ptp(u), np.ptp(v)) / cells)
    U, V = np.arange(u.min() + step / 2, u.max(), step), np.arange(v.min() + step / 2, v.max(), step)
    if not len(U) or not len(V):
        return None
    gu, gv = np.meshgrid(U, V, indexing="ij")
    ok = shapely.contains_xy(p, gu * d[0] + gv * n[0], gu * d[1] + gv * n[1])
    high, best = np.zeros(len(V), int), None
    for i in range(len(U)):
        high = np.where(ok[i], high + 1, 0)
        stack = []
        for j in range(len(V) + 1):  # the largest rectangle under a histogram
            h = high[j] if j < len(V) else 0
            start = j
            while stack and stack[-1][1] >= h:
                start, hh = stack.pop()
                if hh and hh * step >= least and (best is None or hh * (j - start) > best[0]):
                    best = (hh * (j - start), i - hh + 1, i + 1, start, j)
            stack.append((start, h))
    if not best:
        return None
    _, i0, i1, j0, j1 = best
    a, b, c, e = (u.min() + i0 * step, u.min() + i1 * step, v.min() + j0 * step, v.min() + j1 * step)
    return (b - a) * (e - c), d * (a + b) / 2 + n * (c + e) / 2, b - a, e - c


# --- parts ---

def lathe(buf, c, prof, col, sides=16, turn=0.0, close=True):
    """A shape turned round a post at c: prof = [(radius, z), ...] from low to high; col one colour, or one for each step."""
    t = turn + np.arange(sides) * 2 * math.pi / sides
    ring = np.column_stack((np.cos(t), np.sin(t)))
    for k, ((r0, z0), (r1, z1)) in enumerate(zip(prof, prof[1:])):
        q = col[k] if isinstance(col, list) else col
        lo, hi = [(*(c + v * r0), z0) for v in ring], [(*(c + v * r1), z1) for v in ring]
        i = range(sides)
        if r1 < .02:
            buf.add_faces([*lo, (*c, z1)], [(k, (k + 1) % sides, sides) for k in i], q)
        elif r0 < .02:
            buf.add_faces([*hi, (*c, z0)], [((k + 1) % sides, k, sides) for k in i], q)
        else:
            buf.add_faces([*lo, *hi], [(k, (k + 1) % sides, sides + (k + 1) % sides, sides + k) for k in i], q)
    if close and prof[-1][0] > .02:
        r, z = prof[-1]
        buf.add_faces([(*(c + v * r), z) for v in ring], [tuple(range(sides))], col[-1] if isinstance(col, list) else col)


def dome(buf, c, r, z, col, far=False, point=.25, bulge=0.0, tall=1.0):
    """A dome of radius r on height z; gives its top. `point`: how far it is drawn up; `bulge`: an onion."""
    n = 4 if far else 8
    prof = []
    for k in range(n + 1):
        a = k / n * math.pi / 2
        prof.append((r * math.cos(a) * (1 + bulge * math.sin(2 * a)), z + r * tall * math.sin(a) + r * point * (k / n) ** 4))
    prof[-1] = (0, prof[-1][1])
    lathe(buf, c, prof, col, 8 if far else 20)
    return prof[-1][1]


def spike(buf, c, z, size, col=GOLD):
    lathe(buf, c, [(size * .16, z - size * .1), (size * .05, z + size * .5), (size * .16, z + size * .62), (0, z + size)], col, 6)


def cross(buf, f, x, y, z, size, col):
    """Seen from the front: its arms run across the building."""
    t = max(.09, size * .07)
    f.box(buf, x - t, x + t, y - t, y + t, z - .2, z + size, col)
    f.box(buf, x - t, x + t, y - size * .32, y + size * .32, z + size * .6, z + size * .6 + 2 * t, col)


def openings(buf, a, b, z0, z1, wide, gap, col=DARK, top="point", frame=None, out=.07):
    """A row of windows in the wall from a to b (seen from outside: left to right)."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    long = np.linalg.norm(b - a)
    m = int(long // gap)
    if m < 1 or z1 - z0 < .4:
        return
    d = (b - a) / long
    n = np.array([d[1], -d[0]])
    for i in range(m):
        mid = a + d * long * (i + .5) / m
        for grow, q, far in ([(.18, frame, out * .5)] if frame else []) + [(0, col, out)]:
            h, up = wide / 2 + grow, z1 + grow
            low = z0 - grow
            if top == "flat":
                s = [(-h, low), (h, low), (h, up), (-h, up)]
            elif top == "round":
                s = [(-h, low), (h, low)] + [(h * math.cos(t), up - h + h * math.sin(t)) for t in np.linspace(0, math.pi, 6)]
            else:
                s = [(-h, low), (h, low), (h, up - 1.6 * h), (h * .62, up - .6 * h), (0, up), (-h * .62, up - .6 * h), (-h, up - 1.6 * h)]
            buf.add_faces([(*(mid + d * x + n * far), z) for x, z in s], [tuple(range(len(s)))], q)


def round_window(buf, f, x, y, z, r, col=DARK, side=1):
    t = np.linspace(0, 2 * math.pi, 13)[:-1]
    for grow, q, off in ((1.18, CREAM, .05), (1, col, .1)):
        buf.add_faces([(*f.at(x + side * off, y + side * math.cos(a) * r * grow), z + math.sin(a) * r * grow) for a in t], [tuple(range(12))], q)


def gable(roofb, wallb, f, x0, x1, y0, y1, z, top, col, wall, over=.45):
    """A roof with its ridge along the frame from x0 to x1."""
    m, half = (y0 + y1) / 2, (y1 - y0) / 2
    s = (top - z) / half
    ends = (x0 - over, x1 + over)
    lo = z - over * s
    v = f.pts([(ends[0], y0 - over, lo), (ends[1], y0 - over, lo), (ends[1], m, top), (ends[0], m, top), (ends[1], y1 + over, lo), (ends[0], y1 + over, lo)])
    roofb.add_faces(v, [(0, 1, 2, 3), (4, 5, 3, 2)], col)
    wallb.add_faces(v, [(3, 2, 1, 0), (2, 3, 5, 4)], tuple(c * .55 for c in col))
    for x, turn in ((x0, True), (x1, False)):
        t = f.pts([(x, y0, z), (x, y1, z), (x, m, top - .05)])
        wallb.add_faces(t, [(2, 1, 0) if turn else (0, 1, 2)], wall)


def hip(roofb, f, x0, x1, y0, y1, z, top, col, over=.5):
    half = (y1 - y0) / 2
    m, i = (y0 + y1) / 2, min(half, (x1 - x0) / 2 - .01)
    x0, x1, y0, y1 = x0 - over, x1 + over, y0 - over, y1 + over
    v = f.pts([(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z), (x0 + i + over, m, top), (x1 - i - over, m, top)])
    roofb.add_faces(v, [(0, 1, 5, 4), (1, 2, 5), (2, 3, 4, 5), (3, 0, 4)], col)
    roofb.add_faces(v[:4], [(3, 2, 1, 0)], tuple(c * .5 for c in col))


def swept(bufs, f, x0, x1, y0, y1, z, rise, col, trim, over, lift=.1, far=False, gablet=True):
    """The curved roof of East Asia: steeper towards the ridge, with its corners turned up."""
    roofb, plain = bufs["roof_pitched"], bufs["wall_plain"]
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    hx, hy = (x1 - x0) / 2 + over, (y1 - y0) / 2 + over
    ring = [(-1, -1, 1), (0, -1, 0), (1, -1, 1), (1, 0, 0), (1, 1, 1), (0, 1, 0), (-1, 1, 1), (-1, 0, 0)] if far else [
        (-1, -1, 1), (-.62, -1, .22), (0, -1, 0), (.62, -1, .22), (1, -1, 1), (1, -.5, .16), (1, .5, .16),
        (1, 1, 1), (.62, 1, .22), (0, 1, 0), (-.62, 1, .22), (-1, 1, 1), (-1, .5, .16), (-1, -.5, .16)]
    n = len(ring)
    steps = (0, .5, 1) if far else (0, .22, .5, .78, 1)
    stop = .5 if gablet else 1  # the ends go up only so far: above them stands a small gable
    rows = []
    for t in steps:
        ex = hx - min(t, stop) * min(hy, hx * .7)
        ey = hy * (1 - t)
        rows.append([(cx + sx * ex, cy + sy * ey, z + rise * t ** 1.4 + up * lift * hy * 2 * (1 - t) ** 2) for sx, sy, up in ring])
    roofb.add_faces(f.pts([q for r in rows for q in r]), [(k * n + i, k * n + (i + 1) % n, (k + 1) * n + (i + 1) % n, (k + 1) * n + i)
                                                          for k in range(len(steps) - 1) for i in range(n)], col)
    plain.add_faces(f.pts([(q[0], q[1], q[2] - .06) for q in rows[0]]), [tuple(reversed(range(n)))], tuple(c * .45 for c in trim))
    ridge = hx - stop * min(hy, hx * .7)
    t = max(.14, hy * .035)
    f.box(plain, cx - ridge, cx + ridge, cy - t, cy + t, z + rise - .1, z + rise + 2.4 * t, trim)
    if not far:
        for s in (-1, 1):  # the ends of the ridge curl up
            f.box(plain, cx + s * ridge - t * 1.5, cx + s * ridge + t * 1.5, cy - t, cy + t, z + rise, z + rise + 5 * t, trim)
    return z + rise


def base(bufs, b, p, h, wall, far, style="wall_plain", roof=None):
    """The whole footprint as a low flat-roofed body, which the main part rises from."""
    p = shapely.orient_polygons(p)
    bufs[style].add_walls(p, 0, h, wall)
    top = roof or FLAT_ROOF[0]
    if far:
        bufs["roof"].add_poly(p, h, top)
        return
    inner = p.buffer(-.3, join_style="mitre")
    bufs["roof"].add_poly(p, h - .5, top)
    for q in polys(p.difference(inner)):
        q = shapely.orient_polygons(q)
        bufs["wall_plain"].add_walls(q, h - .5, h, wall)
        bufs["roof"].add_poly(q, h, wall)


def colours(b, rnd, walls, roofs):
    return hex_rgb(b["c"]) if b.get("c") else rnd.choice(walls), hex_rgb(b["rc"]) if b.get("rc") else rnd.choice(roofs)


def around(p, f, x0, x1, y0, y1):
    """The long outer walls of a footprint that are not the main part's."""
    main = f.rect(x0, x1, y0, y1).buffer(.8)
    e = np.asarray(p.exterior.simplify(.4).coords)
    return [(a, c) for a, c in zip(e[:-1], e[1:]) if np.linalg.norm(c - a) > 4 and not main.contains(shapely.LineString([a, c]))]


# --- places of worship ---

def church(bufs, b, p, far=False):
    """A nave under a pitched roof with pointed windows, lower parts round it, a tower with a spire, and a cross."""
    rnd, f, wall_b = seed(p), Frame(p), bufs["wall_plain"]
    f.face((-1, .2) if abs(f.d[0]) > .5 else (0, -1))  # the altar is in the east, by custom
    wall, roof = colours(b, rnd, [WHITE, WHITE, CREAM, STONE] if p.area > 60 else [WHITE, CREAM], [*TILE_ROOF[:3], SLATE])
    L, S = f.l, f.w
    floors = b.get("n") or 0
    eave = max(min(.55 * S, 9.5), 3.2 if S > 5 else 2.4)
    if floors > 2:
        eave = floors * 3.4
    rise = min(.5 * S, 8.5) if floors < 4 else min(.32 * S, 5)
    if b["h"]:  # measured, most often with its tower
        tall = b["h"]
        k = tall / ((eave + rise) * 1.45 if p.area > 110 else eave + rise)
        k = min(max(k, .5), 1.7)
        eave, rise = eave * k, rise * min(k, 1.25)
    top = eave + rise
    solid = f.l * f.w > .86 * p.area
    aisle = eave if floors > 2 else eave * .62
    if not solid:
        base(bufs, b, p, aisle, wall, far, roof=FLAT_ROOF[1])
    x0, x1, y0, y1 = -L / 2, L / 2, -S / 2, S / 2
    f.box(wall_b, x0, x1, y0, y1, 0, eave, wall)
    gable(bufs["roof_pitched"], wall_b, f, x0, x1, y0, y1, eave, top, roof, wall)
    if b.get("cross", True) and not solid:  # transepts
        g = largest(p, f.n, least=1.3 * S)
        if g and g[3] > .15 * L and abs((g[1] - f.c) @ f.n) < .3 * S and S > 5:
            t = Frame.__new__(Frame)
            t.c, t.l, t.w, t.d, t.n = g[1], g[2], min(g[3], S), f.n, -f.d
            t.box(wall_b, -t.l / 2, t.l / 2, -t.w / 2, t.w / 2, 0, eave, wall)
            gable(bufs["roof_pitched"], wall_b, t, -t.l / 2, t.l / 2, -t.w / 2, t.w / 2, eave, eave + rise * min(1, t.w / S) * .96, roof, wall)
    trim = tuple(min(1, c * 1.1) for c in wall)
    if p.area < 110:  # a chapel: a bell gable instead of a tower
        w = max(.5, S * .16)
        if S > 3.5:
            f.box(wall_b, x1 - .5, x1, -w, w, top - .8, top + 1.4, wall)
            top += 1.4
        cross(wall_b, f, x1 - .25, 0, top, max(.7, S * .16), DARK)
    else:
        s = min(max(.27 * S, 2.6), 7)
        beside = S > 15  # a wide hall has its tower at the corner
        cx, cy = x1 - s / 2 + (.6 if not beside else .3), (rnd.choice((-1, 1)) * (S / 2 - s / 2 + .3) if beside else 0)
        high = max(top + 1.2 * s, eave * 1.9) if not b["h"] else max(b["h"] - 1.9 * s, top + .3 * s)
        f.box(wall_b, cx - s / 2, cx + s / 2, cy - s / 2, cy + s / 2, 0, high, wall)
        tip = high + s * (1.7 if not beside else 1.1)
        c, r = f.at(cx, cy), s / math.sqrt(2) * 1.06
        lathe(bufs["roof_pitched"], c, [(r, high), (0, tip)], roof, 4, math.atan2(f.d[1], f.d[0]) + math.pi / 4)
        cross(wall_b, f, cx, cy, tip - .2, max(1.6, s * .55) * (1.4 if far else 1), GOLD if not far else WHITE)
        if not far:
            f.box(wall_b, cx - s / 2 - .15, cx + s / 2 + .15, cy - s / 2 - .15, cy + s / 2 + .15, high - .5, high - .15, trim)
            q = [f.at(cx + a * s / 2, cy + e * s / 2) for a, e in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
            for k in range(4):  # the belfry
                openings(wall_b, q[k], q[(k + 1) % 4], high - 1.1 * s, high - .9, s * .34, s * .99, DARK, frame=trim)
            if not beside:
                openings(wall_b, f.at(cx + s / 2, cy - s / 2), f.at(cx + s / 2, cy + s / 2), .1, min(3.4, eave * .6), min(1.6, s * .4), s * .99, WOOD, frame=trim)
    if far:
        return
    lancet = .75 if S < 9 else 1.05
    lo, hi = (1.5, eave - .7) if solid and floors < 3 else (aisle + .5, eave - .3)
    levels = [(1.3 + k * 3.4, 3.1 + k * 3.4) for k in range(int(floors))] if floors > 2 else [(lo, hi)]
    for z0, z1 in levels:
        for a, c in ((f.at(x0, y0), f.at(x1, y0)), (f.at(x1, y1), f.at(x0, y1))):
            openings(wall_b, a, c, z0, z1, lancet, 3.6, frame=trim)
        if not solid:
            for a, c in around(p, f, x0, x1, y0, y1):
                openings(wall_b, a, c, z0 if floors > 2 else 1.2, z1 if floors > 2 else aisle - .7, lancet, 3.6, frame=trim)
    if S > 6:
        round_window(wall_b, f, x0, 0, eave + rise * .25, min(1.7, S * .1), side=-1)
        if p.area >= 110 and S > 15:
            round_window(wall_b, f, x1, 0, eave + rise * .2, min(2.4, S * .1))
            openings(wall_b, f.at(x1, -S * .22), f.at(x1, S * .22), .1, min(4.2, eave * .5), 1.9, S * .14, WOOD, frame=trim)
            cross(wall_b, f, x1 - .2, 0, top, 1.8, WHITE)


def orthodox(bufs, b, p, far=False):
    """A square hall under five domes on drums."""
    rnd, f, buf = seed(p), Frame(p), bufs["wall_plain"]
    wall, roof = colours(b, rnd, [WHITE, CREAM, STONE], [(.24, .44, .40), GOLD, (.24, .36, .56), SLATE])
    S = f.w
    h = max(min(.6 * S, 11), 3.5)
    if b["h"]:
        h = min(max(b["h"] * .5, 3), 24)
    base(bufs, b, p, h, wall, far, roof=SLATE)
    r = min(max(.24 * S, 1.1), 7)
    onion = .16
    spots = [(0, 0, 1)] + ([(x * S * .33, y * S * .33, .52) for x in (-1, 1) for y in (-1, 1)] if S > 9 else [])
    for x, y, k in spots:
        c, q = f.at(x, y), r * k
        drum = h + q * (1.5 if k == 1 else 1.7)
        lathe(buf, c, [(q, h - .6), (q, drum), (q * 1.12, drum), (q * 1.12, drum + q * .12)], wall, 8 if far else 16)
        top = dome(buf, c, q * 1.08, drum + q * .12, roof, far, .5, onion)
        cross(buf, f, *(((c - f.c) @ f.d), ((c - f.c) @ f.n)), top - .1, max(1, q * .7), GOLD)
        if not far:
            t = np.arange(8) * math.pi / 4
            for a in t:
                e, o = np.array([math.cos(a), math.sin(a)]), np.array([-math.sin(a), math.cos(a)])
                openings(buf, c + e * q - o * q * .3, c + e * q + o * q * .3, h + q * .35, drum - q * .15, q * .28, q * .55, top="round")
    if not far:
        for a, c in around(p, f, 0, 0, 0, 0):
            openings(buf, a, c, h * .3, h * .82, .9, 3.6, top="round", frame=WHITE)


def mosque(bufs, b, p, far=False):
    """A prayer hall with arches, a dome in the middle and slender minarets; or, in the Malay world, a roof in three tiers."""
    rnd, f, buf = seed(p), Frame(p), bufs["wall_plain"]
    malay = b.get("cc") in ("ID", "MY", "SG", "BN") and rnd.random() < .33 and not b.get("r")
    wall, roof = colours(b, rnd, [WHITE, WHITE, CREAM], [TILE_ROOF[0], TILE_ROOF[2], (.22, .42, .36)] if malay else [GOLD, (.20, .45, .42), (.86, .87, .85), (.25, .42, .58)])
    L, S = f.l, f.w
    h = max(min(.38 * S, 8), 3.4)
    if (b.get("n") or 0) > 1:
        h = b["n"] * 3.8
    if b["h"]:
        h = min(max(b["h"] * (.5 if b["h"] > 9 else .75), 3), 30)
    base(bufs, b, p, h, wall, far)
    if malay:
        z, w = h, S * .96
        for k in range(3):
            c = w * (1, .62, .3)[k] / 2
            up = w * (.17, .15, .22)[k]
            if k:
                f.box(buf, -c * .8, c * .8, -c * .8, c * .8, z - .5, z + w * .05, wall)
                z += w * .05
            q = c * math.sqrt(2) * 1.05
            next_ = w * (.62, .3, 0)[k] / 2 * .78 * math.sqrt(2)
            lathe(bufs["roof_pitched"], f.c, [(q, z), (next_, z + up)], roof, 4, math.atan2(f.d[1], f.d[0]) + math.pi / 4)
            z += up
        spike(buf, f.c, z - .1, max(1, S * .07))
        peak = z
    else:
        r = min(max(.27 * S, 1.1), 12)
        lathe(buf, f.c, [(r * 1.06, h - .6), (r * 1.06, h + r * .34), (r, h + r * .34)], wall, 8 if far else 24, close=False)
        peak = dome(buf, f.c, r * 1.02, h + r * .34, roof, far, .28, .05)
        spike(buf, f.c, peak - .1, max(1, r * .4))
        if S > 15 and not far:
            for x in (-1, 1):
                for y in (-1, 1):
                    c, q = f.at(x * (L / 2 - S * .13), y * S * .37), r * .27
                    lathe(buf, c, [(q, h - .6), (q, h + q * .5)], wall, 12, close=False)
                    spike(buf, c, dome(buf, c, q * 1.05, h + q * .5, roof, False, .3, .05) - .05, q)
    if p.area > 130:
        many = 4 if p.area > 3800 else 2 if p.area > 1300 else 1
        r = min(max(.045 * S, .75), 1.9)
        high = max(peak * 1.3, h + 11) if p.area > 400 else max(peak * 1.15, h + 5)
        for x, y in ((1, 1), (1, -1), (-1, 1), (-1, -1))[:many]:
            c = f.at(x * (L / 2 - r * 1.1), y * (S / 2 - r * 1.1))
            n = 5 if far else 10
            lathe(buf, c, [(r * 1.15, 0), (r, h + 1), (r * .86, high * .74), (r * 1.5, high * .765), (r * 1.5, high * .79), (r * .72, high * .79), (r * .66, high * .9), (r * .95, high * .91)], wall, n)
            top = dome(buf, c, r * .9, high * .91, roof if not malay else GOLD, far, .9, .1)
            spike(buf, c, top - .1, r * 1.3)
    if not far:
        for a, c in around(p, f, 0, 0, 0, 0):
            for z0, z1 in [(.3, min(h - .8, 4.2))] + ([(4.9, h - .9)] if h > 7 else []):
                openings(buf, a, c, z0, z1, 1.7, 3.4, frame=tuple(x * .9 for x in wall) if z0 < 1 else WHITE)


TIERS = [(.86, .80, .66), (.36, .56, .62), (.80, .52, .46), (.52, .62, .42), (.84, .68, .40), (.62, .50, .62)]


def gopuram(bufs, b, p, far=False):
    """A low hall behind a gate tower in many painted storeys, and a small domed tower over the shrine."""
    rnd, f, buf = seed(p), Frame(p), bufs["wall_plain"]
    f.face((1, 0) if abs(f.d[0]) > .5 else (0, 1))  # they open to the east
    L, S = f.l, f.w
    h = max(min(.3 * S, 5.5), 3)
    if (b.get("n") or 0) > 1:
        h = b["n"] * 3.4
    wall = hex_rgb(b["c"]) if b.get("c") else CREAM
    base(bufs, b, p, h, wall, far)
    high = min(max(.85 * S, h + 4), 22) + (h if h > 6 else 0)
    if b["h"] > h + 3:
        high = min(b["h"], 60)
    wx, wy = min(.17 * L, .3 * S), min(.27 * S, 8)
    n = max(3, min(7, round((high - h) / 2.1)))
    x = L / 2 - wx * .8
    f.box(buf, x - wx, x + wx, -wy, wy, 0, h + .4, wall)
    z, step = h + .4, (high - h - .4) / (n + 1)
    for k in range(n):
        s = 1 - .52 * k / n
        f.box(buf, x - wx * s, x + wx * s, -wy * s, wy * s, z, z + step * .72, TIERS[(k + 1) % len(TIERS)])
        f.box(buf, x - wx * s - .22, x + wx * s + .22, -wy * s - .22, wy * s + .22, z + step * .72, z + step, TIERS[(k * 2) % len(TIERS)])
        if not far:
            q = [f.at(x + wx * s, -wy * s), f.at(x + wx * s, wy * s), f.at(x - wx * s, wy * s), f.at(x - wx * s, -wy * s)]
            for a, c in ((q[0], q[1]), (q[2], q[3])):
                openings(buf, a, c, z + .1, z + step * .66, .55, 1.1, TIERS[(k + 3) % len(TIERS)], top="round")
        z += step
    s = .46  # the barrel on top, with its row of gilded points
    t = np.linspace(0, math.pi, 7)
    for (a0, a1) in zip(t, t[1:]):
        q = [(x + wx * s * math.cos(a), z + step * .95 * math.sin(a)) for a in (a0, a1)]
        buf.add_faces(f.pts([(q[0][0], -wy * s, q[0][1]), (q[0][0], wy * s, q[0][1]), (q[1][0], wy * s, q[1][1]), (q[1][0], -wy * s, q[1][1])]), [(0, 1, 2, 3)], TIERS[0])
    for y, turn in ((-wy * s, False), (wy * s, True)):
        ends = f.pts([(x + wx * s * math.cos(a), y, z + step * .95 * math.sin(a)) for a in t])
        buf.add_faces(ends, [tuple(range(7)) if not turn else tuple(reversed(range(7)))], TIERS[4])
    if not far:
        for y in np.linspace(-.8, .8, 5):
            spike(buf, f.at(x, y * wy * s), z + step * .9, max(.7, step * .6))
    if L > 9:  # over the shrine
        c, r = f.at(-L * .28, 0), min(.13 * S, 2.6)
        lathe(buf, c, [(r * 1.4, h - .6), (r * 1.4, h + r), (r, h + r), (r, h + 1.9 * r)], [TIERS[0], TIERS[2], TIERS[1]], 4, math.atan2(f.d[1], f.d[0]) + math.pi / 4)
        spike(buf, c, dome(buf, c, r * .95, h + 1.9 * r, TIERS[4], far, .4, .15) - .05, r)
    if not far:
        for a, c in around(p, f, 0, 0, 0, 0):
            openings(buf, a, c, .3, h - 1, 1.5, 3.2, (.30, .20, .16), top="flat", frame=TIERS[2])


def shikhara(bufs, b, p, far=False):
    """The curved spire of northern India over the shrine, with stepped roofs in front of it."""
    rnd, f, buf = seed(p), Frame(p), bufs["wall_plain"]
    f.face((1, 0) if abs(f.d[0]) > .5 else (0, 1))
    L, S = f.l, f.w
    wall, _ = colours(b, rnd, [(.88, .80, .66), (.84, .60, .48), WHITE], [GOLD])
    h = max(min(.35 * S, 5), 2.8)
    base(bufs, b, p, h, wall, far)
    r = min(max(.3 * S, 1.1), 7)
    high = b["h"] if b["h"] > h + 2 else h + r * 3.6
    c = f.at(-L / 2 + min(L / 2, r * 1.3), 0)
    prof = [(r * (1 - .72 * t ** 2.1), h - .6 + (high - h) * .84 * t) for t in np.linspace(0, 1, 4 if far else 9)]
    turn = math.atan2(f.d[1], f.d[0]) + math.pi / 8
    lathe(buf, c, prof, wall, 8, turn)
    z = prof[-1][1]
    lathe(buf, c, [(r * .22, z), (r * .4, z + r * .1), (r * .4, z + r * .25), (r * .2, z + r * .36)], GOLD, 12)
    spike(buf, c, z + r * .3, r * .6)
    if L > 2.6 * r:
        w = min(S * .42, 5)
        lathe(buf, f.at(L / 2 - w * 1.15, 0), [(w * 1.3, h - .3), (w * 1.05, h + w * .25), (w * 1.05, h + w * .3), (w * .7, h + w * .55), (w * .7, h + w * .6), (0, h + w)],
              wall, 4, math.atan2(f.d[1], f.d[0]) + math.pi / 4)
    if not far:
        for a, e in around(p, f, 0, 0, 0, 0):
            openings(buf, a, e, .3, h - .8, 1.3, 2.9, (.32, .22, .18), top="round", frame=WHITE)


def halls(p, b, deep=1.55):
    """Temples with depth are halls one behind the other, with courts between them."""
    f = Frame(p)
    f.l, f.w, f.d, f.n = (f.w, f.l, f.n, -f.d) if f.l > f.w else (f.l, f.w, f.d, f.n)  # the front is a long side: x runs from back to front
    return f


def chinese(bufs, b, p, far=False):
    """Halls on a stone floor: red walls and posts under curved tiled roofs with turned-up corners."""
    rnd, f, buf = seed(p), Frame(p), bufs["wall_plain"]
    wall, roof = colours(b, rnd, [(.62, .24, .18), (.70, .30, .20), CREAM], FAITH_ROOF["chinese"])
    L, S, floors = f.l, f.w, b.get("n") or 0
    trim = tuple(c * .8 for c in roof)
    low = 0
    main = L * S
    if floors > 2:  # a tall temple: the hall stands on the lower floors
        low = (floors - 1) * 3.4
        base(bufs, b, p, low, CREAM, far, "wall_civic")
    elif main < .8 * p.area:
        base(bufs, b, p, 3.4, wall, far, roof=FLAT_ROOF[1])
    n = min(3, max(1, round(L / S / 1.5))) if L > 22 else 1
    for k in range(n):
        x0 = -L / 2 + L * k / n
        x1 = x0 + L / n * (.72 if n > 1 else 1)
        across = n > 1 and x1 - x0 < S  # the roof runs along the longer side
        g = Frame.__new__(Frame)
        mid = f.at((x0 + x1) / 2, 0)
        g.c, g.l, g.w, g.d, g.n = (mid, S, x1 - x0, f.n, -f.d) if across else (mid, x1 - x0, S, f.d, f.n)
        hx, hy = g.l / 2, g.w / 2
        over = min(1.6, .14 * g.w)
        big = g.w > 11 and k == n // 2
        e = min(max(.34 * g.w, 2.9), 6.5) * (1.15 if big else 1)
        rise = min(max(.36 * g.w, 1.3), 7)
        if b["h"] and n == 1:
            room = max(b["h"] - low, 3.5)
            q = room / ((e + rise) * (1.35 if big else 1))
            e, rise = e * min(q, 2.2), rise * min(q, 1.5)
        inner = .8 if g.w > 6 else .25
        g.box(buf, -hx, hx, -hy, hy, low, low + .5, STONE)
        g.box(buf, -hx + inner, hx - inner, -hy + inner, hy - inner, low + .5, low + e, wall)
        if not far:
            m = max(2, round(g.l / 3.6))
            for s in (-1, 1):
                for i in range(m + 1):
                    c = g.at(-hx + .4 + (g.l - .8) * i / m, s * (hy - .4))
                    buf.add_walls(shapely.orient_polygons(shapely.Point(c).buffer(.2, quad_segs=1)), low + .5, low + e + .1, (.56, .16, .12))
            for a, c in ((g.at(-hx + inner, -hy + inner), g.at(hx - inner, -hy + inner)), (g.at(hx - inner, hy - inner), g.at(-hx + inner, hy - inner))):
                openings(buf, a, c, low + .6, low + e - .9, 1.5, 2.5, (.26, .13, .10), top="flat", frame=GOLD)
        if big:  # two roofs, one over the other
            swept(bufs, g, -hx, hx, -hy, hy, low + e, rise * .42, roof, trim, over, .07, far)
            z = low + e + rise * .3
            g.box(buf, -hx * .66, hx * .66, -hy * .56, hy * .56, z - .4, z + rise * .34, wall)
            swept(bufs, g, -hx * .66, hx * .66, -hy * .56, hy * .56, z + rise * .34, rise * .75, roof, trim, over, .1, far)
        else:
            swept(bufs, g, -hx, hx, -hy, hy, low + e, rise, roof, trim, over, .09, far)


def japanese(bufs, b, p, far=False):
    """A wooden hall under one deep grey roof."""
    rnd, f, buf = seed(p), Frame(p), bufs["wall_plain"]
    wall, roof = colours(b, rnd, [(.80, .76, .68), WOOD, (.86, .84, .78)], FAITH_ROOF["japanese"])
    S, L = f.w, f.l
    if L * S < .8 * p.area:
        base(bufs, b, p, 3, wall, far, roof=SLATE)
    e = min(max(.32 * S, 2.6), 5.5)
    rise = min(max(.5 * S, 1.4), 10)
    if b["h"]:
        k = min(max(b["h"] / (e + rise), .7), 2)
        e, rise = e * k, rise * k
    over = min(2.4, .18 * S)
    f.box(buf, -L / 2, L / 2, -S / 2, S / 2, 0, .5, STONE)
    f.box(buf, -L / 2 + .5, L / 2 - .5, -S / 2 + .5, S / 2 - .5, .5, e, wall)
    if not far:
        for a, c in ((f.at(-L / 2 + .5, -S / 2 + .5), f.at(L / 2 - .5, -S / 2 + .5)), (f.at(L / 2 - .5, S / 2 - .5), f.at(-L / 2 + .5, S / 2 - .5))):
            openings(buf, a, c, .7, e - .5, 1.7, 2.1, (.24, .18, .14), top="flat", frame=WOOD)
    swept(bufs, f, -L / 2, L / 2, -S / 2, S / 2, e, rise, roof, tuple(c * .75 for c in roof), over, .06, far)


def wat(bufs, b, p, far=False):
    """White walls under steep roofs in overlapping tiers, with gilded points."""
    rnd, f, buf = seed(p), Frame(p), bufs["wall_plain"]
    f.face((1, 0) if abs(f.d[0]) > .5 else (0, 1))
    wall, roof = colours(b, rnd, [WHITE], FAITH_ROOF["wat"])
    L, S = f.l, f.w
    if L * S < .8 * p.area:
        base(bufs, b, p, 3.2, wall, far, roof=FLAT_ROOF[1])
    e = min(max(.42 * S, 2.8), 7)
    if (b.get("n") or 0) > 2:
        e = b["n"] * 3.4
    rise = min(max(.62 * S, 2), 11)
    f.box(buf, -L / 2, L / 2, -S / 2, S / 2, 0, .6, STONE)
    f.box(buf, -L / 2 + .5, L / 2 - .5, -S / 2 + .5, S / 2 - .5, .6, e, wall)
    green, roofb = (.20, .42, .30), bufs["roof_pitched"]
    # low roofs along the sides, then three steep ones, the middle one highest
    for s in (-1, 1):
        lo, hi = f.pts([(-L / 2 - .3, s * (S / 2 + .7), e - .7), (L / 2 + .3, s * (S / 2 + .7), e - .7)]), f.pts([(-L / 2 - .3, s * S * .27, e + rise * .22), (L / 2 + .3, s * S * .27, e + rise * .22)])
        roofb.add_faces([lo[0], lo[1], hi[1], hi[0]] if s < 0 else [lo[1], lo[0], hi[0], hi[1]], [(0, 1, 2, 3)], roof)
        buf.add_faces([lo[0], lo[1], hi[1], hi[0]] if s < 0 else [lo[1], lo[0], hi[0], hi[1]], [(3, 2, 1, 0)], WOOD)
    for k, (part, up) in enumerate(((1, 0), (.72, .09), (.42, .18)) if L > 9 else ((1, 0),)):
        z, t, w = e + rise * (.2 + up), e + rise * (.86 + up), S * .3
        x = L / 2 * part + .3
        f.box(buf, -x + .4, x - .4, -w, w, e, z + .05, wall)
        gable(roofb, buf, f, -x, x, -w, w, z, t, roof if k % 2 == 0 or far else tuple(c * .9 for c in roof), GOLD, .5)
        if not far:
            for s in (-1, 1):
                for y in (-1, 1):  # green edge down the gable, and the gilded points
                    a, c = np.array([*f.at(s * (x + .5), y * (w + .5)), z - .1]), np.array([*f.at(s * (x + .5), 0), t + .12])
                    bar(buf, a, c, .16, green, 4)
                    spike(buf, a[:2], a[2], .9)
                spike(buf, f.at(s * (x + .5), 0), t, 1.8)
    if not far:
        for a, c in ((f.at(-L / 2 + .5, -S / 2 + .5), f.at(L / 2 - .5, -S / 2 + .5)), (f.at(L / 2 - .5, S / 2 - .5), f.at(-L / 2 + .5, S / 2 - .5)),
                     (f.at(L / 2 - .5, -S / 2 + .5), f.at(L / 2 - .5, S / 2 - .5))):
            openings(buf, a, c, 1.2, e - 1.1, 1.1, 2.8, (.35, .16, .12), frame=GOLD)


def stupa(bufs, b, p, far=False):
    """A bell on terraces, drawn out to a point."""
    f, buf = Frame(p), bufs["wall_plain"]
    gold = b.get("cc") in ("MM", "TH", "LA")
    col = hex_rgb(b["c"]) if b.get("c") else GOLD if gold else WHITE
    r = min(f.w / 2, 40)
    high = b["h"] or r * (2.3 if gold else 1.9)
    n = 8 if far else 24
    base(bufs, b, p, max(.6, high * .06), STONE, far)
    prof = [(1, .06), (1, .12), (.86, .12), (.86, .18), (.74, .18), (.72, .24), (.70, .34), (.60, .45), (.38, .53), (.22, .56), (.22, .62), (.16, .63), (.05, .93), (0, 1)]
    lathe(buf, f.c, [(r * .96 * a, high * z) for a, z in (prof[::2] + [prof[-1]] if far else prof)], col if gold else [col] * 9 + [GOLD] * 4 if not far else col, n)


def tiers(bufs, b, p, far=False):
    """Nepal and Bali: roof over roof, each smaller than the one below."""
    rnd, f, buf = seed(p), Frame(p), bufs["wall_plain"]
    wall, roof = colours(b, rnd, [BRICK, (.66, .40, .30)], [(.36, .22, .16), (.30, .28, .26)])
    if f.w * f.l < .7 * p.area or f.l > 1.7 * f.w:
        base(bufs, b, p, 3, wall, far)
    n = 2 if f.w < 6 else 3 if f.w < 12 else 5
    r, z = min(f.w, 14) / 2 * .7, 0
    step = b["h"] / (n + .6) if b["h"] else max(2.6, r * 1.1)
    turn = math.atan2(f.d[1], f.d[0]) + math.pi / 4
    for k in range(n):
        s = 1 - .7 * k / n
        q = r * s
        f.box(buf, -q, q, -q, q, z, z + step * .62, wall)
        z += step * .55
        lathe(bufs["roof_pitched"], f.c, [(q * 1.5 * math.sqrt(2), z), (q * .7 * math.sqrt(2), z + step * .5)], roof, 4, turn, close=False)
        lathe(buf, f.c, [(q * 1.5 * math.sqrt(2), z - .12), (q * 1.5 * math.sqrt(2), z)], WOOD, 4, turn, close=False)
        z += step * .45
    spike(buf, f.c, z - .3, max(1.2, r * .5))


def gurdwara(bufs, b, p, far=False):
    """White, with a ribbed dome in the middle and a small one on each corner."""
    f, buf = Frame(p), bufs["wall_plain"]
    wall = hex_rgb(b["c"]) if b.get("c") else WHITE
    S, L = f.w, f.l
    h = max(min(.45 * S, 9), 4)
    if b["h"] or (b.get("n") or 0) > 1:
        h = max(b["h"] * .65, (b.get("n") or 0) * 3.6, 3.5)
    base(bufs, b, p, h, wall, far)
    gold = seed(p).random() < .5
    r = min(max(.22 * S, 1), 7)
    for x, y, q in ((0, 0, r), *(((x * (L / 2 - r * .5), y * (S / 2 - r * .5), r * .36) for x in (-1, 1) for y in (-1, 1)) if S > 7 else ())):
        c = f.at(x, y)
        lathe(buf, c, [(q, h - .5), (q, h + q * .7), (q * 1.15, h + q * .7), (q * 1.15, h + q * .82)], wall, 8 if far else 16)
        spike(buf, c, dome(buf, c, q * 1.02, h + q * .82, GOLD if gold else wall, far, .3, .14) - .05, max(.8, q * .6))
    if not far:
        for a, c in around(p, f, 0, 0, 0, 0):
            for z in np.arange(0, max(h - 3, 1), 3.6):
                openings(buf, a, c, z + .5, z + 3, 1.3, 3, frame=CREAM)


def synagogue(bufs, b, p, far=False):
    """A plain hall with tall round-headed windows under a low roof."""
    rnd, f, buf = seed(p), Frame(p), bufs["wall_plain"]
    wall, roof = colours(b, rnd, [CREAM, STONE, BRICK], [SLATE, *TILE_ROOF[:2]])
    L, S = f.l, f.w
    h = max(min(.5 * S, 9), 4)
    if (b.get("n") or 0) > 1:
        h = b["n"] * 3.6
    if b["h"]:
        h = b["h"] * .8
    base(bufs, b, p, h, wall, far)
    hip(bufs["roof_pitched"], f, -L / 2, L / 2, -S / 2, S / 2, h, h + min(.25 * S, 4), roof, .3)
    if not far:
        for a, c in around(p, f, 0, 0, 0, 0):
            openings(buf, a, c, 1.4, h - .9, 1.2, 3.6, top="round", frame=WHITE)


# --- sport ---

SEATS = [(.24, .36, .52), (.62, .27, .22), (.70, .70, .68)]


def stadium(bufs, b, p, far=False):
    """An open field with stands sloping down to it from a high outer wall, half of them under a roof."""
    buf = bufs["wall_plain"]
    p = shapely.orient_polygons(p)
    out = Polygon(p.exterior)
    hole = max((Polygon(r) for r in p.interiors), key=lambda q: q.area, default=None)
    c = np.asarray((hole or out).centroid.coords[0])
    f = Frame(out)
    deep = .2 * min(f.w, 200)
    n = 28 if far else 72
    ring = []
    for a in np.arange(n) * 2 * math.pi / n:
        v = np.array([math.cos(a), math.sin(a)])
        ray = shapely.LineString([c, c + v * 1000])
        far_ = [np.linalg.norm(np.asarray(q) - c) for g in getattr(ray.intersection(out), "geoms", [ray.intersection(out)]) for q in g.coords]
        r1 = max(far_, default=1)
        near = ray.intersection(hole) if hole is not None and hole.area > .15 * out.area else None
        r0 = max((np.linalg.norm(np.asarray(q) - c) for q in near.coords), default=0) if near is not None and near.geom_type == "LineString" else 0
        ring.append((v, r0 or max(r1 - deep, r1 * .35), r1))
    h = b["h"] if b["h"] > 9 else min(max(.11 * f.w, 9), 34)
    tint = SEATS[seed(p).randrange(3)]
    at = lambda i, t: ring[i % n][0] * (ring[i % n][1] + (ring[i % n][2] - ring[i % n][1]) * t) + c
    steps = 2 if far else 6
    high = lambda t: 1.2 + (h - 1.2) * t ** 1.25
    for i in range(n):
        for k in range(steps):
            t0, t1 = k / steps * .93, (k + 1) / steps * .93
            q = [(*at(i, t0), high(t0)), (*at(i, t1), high(t1)), (*at(i + 1, t1), high(t1)), (*at(i + 1, t0), high(t0))]
            aisle = i % 6 == 0 and not far
            buf.add_faces(q, [(0, 1, 2, 3)], (.66, .66, .64) if aisle else tuple(x * (1.08 if k % 2 else .94) for x in tint))
        a, e = at(i, 1), at(i + 1, 1)
        bufs["wall_civic"].add_faces([(*a, 0), (*e, 0), (*e, h), (*a, h)], [(0, 1, 2, 3)], WHITE)
        i0, i1 = at(i, .93), at(i + 1, .93)
        buf.add_faces([(*a, h), (*e, h), (*i1, high(.93)), (*i0, high(.93))], [(0, 1, 2, 3)], (.7, .7, .68))
        lo, l1 = at(i, 0), at(i + 1, 0)
        buf.add_faces([(*l1, .1), (*lo, .1), (*lo, 1.2), (*l1, 1.2)], [(0, 1, 2, 3)], (.8, .8, .78))
        # a roof over the long sides
        if abs(ring[i][0] @ f.n) > .45:
            up = h + .16 * h
            o0, o1, r0, r1 = at(i, 1.03), at(i + 1, 1.03), at(i, .42), at(i + 1, .42)
            v = [(*r0, up + 1.2), (*o0, up), (*o1, up), (*r1, up + 1.2)]
            buf.add_faces(v, [(0, 1, 2, 3)], WHITE)
            buf.add_faces([(x, y, z - .25) for x, y, z in v], [(3, 2, 1, 0)], (.6, .6, .6))
            if i % (2 if far else 4) == 0:
                bar(buf, (*o0, 0), (*o0, up), .35, STEEL_POST, 4)
    field = Polygon([at(i, 0) for i in range(n)])
    if field.is_valid:
        buf.add_poly(shapely.orient_polygons(field), .16, (.60, .33, .25))
        grass = Frame(field)
        pitch = grass.rect(-.41 * grass.l, .41 * grass.l, -.41 * grass.w, .41 * grass.w)
        buf.add_poly(shapely.orient_polygons(pitch), .24, (.30, .47, .22))


def stand(bufs, b, p, far=False):
    """Rows of seats under a roof on posts."""
    f, buf = Frame(p), bufs["wall_plain"]
    way = np.asarray(b["to"]) - f.c if b.get("to") else f.n
    g = Frame.__new__(Frame)
    s = 1 if f.n @ way > 0 else -1  # x: from the back to the field
    g.c, g.l, g.w, g.d, g.n = f.c, f.w, f.l, f.n * s, -f.d * s
    D, W = g.l, g.w
    h = min(max(.55 * D, 3), 14)
    roof = max(b["h"] if b["h"] > h + 2 else 0, h + 3)
    m = 2 if far else max(3, min(12, int(D / .9)))
    tint = SEATS[seed(p).randrange(3)]
    for k in range(m):
        x0, x1 = -D / 2 + D * k / m, -D / 2 + D * (k + 1) / m
        g.box(buf, x0, x1, -W / 2, W / 2, 0, max(.5, h * (1 - k / m)), tint if k else (.75, .75, .72))
    v = g.pts([(-D / 2 - .4, -W / 2, roof - .8), (D * .3, -W / 2, roof), (D * .3, W / 2, roof), (-D / 2 - .4, W / 2, roof - .8)])
    buf.add_faces(v, [(0, 1, 2, 3)], WHITE)
    buf.add_faces([(x, y, z - .2) for x, y, z in v], [(3, 2, 1, 0)], (.55, .55, .55))
    for y in np.linspace(-W / 2 + .4, W / 2 - .4, max(2, round(W / 9))):
        bar(buf, (*g.at(-D / 2 + .2, y), 0), (*g.at(-D / 2 + .2, y), roof - .7), .18, STEEL_POST, 4)


def vault(buf, f, x0, x1, y0, y1, z, rise, col, far=False, ends=True, inside=None):
    """A roof in one arch across the frame."""
    n = 6 if far else 12
    y, r = (y0 + y1) / 2, (y1 - y0) / 2
    a = np.linspace(-1, 1, n + 1)
    row = [(y + r * t, z + rise * (1 - t * t)) for t in a]
    for (p0, z0), (p1, z1) in zip(row, row[1:]):
        v = f.pts([(x0, p0, z0), (x1, p0, z0), (x1, p1, z1), (x0, p1, z1)])
        buf.add_faces(v, [(0, 1, 2, 3)], col)
        if inside:
            buf.add_faces([(a_, b_, c_ - .15) for a_, b_, c_ in v], [(3, 2, 1, 0)], inside)
    if ends:
        for x, turn in ((x0, True), (x1, False)):
            s = f.pts([(x, q, h) for q, h in row])
            buf.add_faces(s, [tuple(range(n + 1)) if turn else tuple(reversed(range(n + 1)))], WHITE)


def hall(bufs, b, p, far=False):
    """A sports hall or hangar: hardly a window, and one wide arched roof."""
    rnd, f, buf = seed(p), Frame(p), bufs["wall_plain"]
    wall, roof = colours(b, rnd, [WHITE, (.80, .82, .83), CREAM], [(.62, .67, .70), (.44, .54, .60), (.72, .72, .70)])
    L, S = f.l, f.w
    h = b["h"] or 11
    rise = min(.16 * S, 8, .4 * h)
    e = h - rise
    base(bufs, b, p, e * .8 if L * S < .86 * p.area else e, wall, far, "wall_civic" if L * S < .86 * p.area else "wall_plain")
    f.box(buf, -L / 2, L / 2, -S / 2, S / 2, 0, e, wall)
    vault(buf, f, -L / 2 - .4, L / 2 + .4, -S / 2 - .4, S / 2 + .4, e, rise, roof, far)
    if not far:
        for a, c in ((f.at(-L / 2, -S / 2), f.at(L / 2, -S / 2)), (f.at(L / 2, S / 2), f.at(-L / 2, S / 2))):
            openings(buf, a, c, e * .82, e * .82 + 1.1, 3.4, 4.2, GLASS, top="flat")
        for t in np.arange(-L / 2, L / 2 + .1, max(6, L / 12)):  # ribs
            row = [(-1, 0), (-.6, .64), (0, 1), (.6, .64), (1, 0)]
            for (a0, u0), (a1, u1) in zip(row, row[1:]):
                bar(buf, (*f.at(t, a0 * S / 2), e + rise * u0 + .02), (*f.at(t, a1 * S / 2), e + rise * u1 + .02), .14, tuple(x * .85 for x in roof), 3)
        openings(buf, f.at(L / 2, -S * .3), f.at(L / 2, S * .3), .1, min(3.4, e * .6), 3, S * .3, GLASS, top="flat", frame=WHITE)


# --- trains ---

def way_down(bufs, b, p, far=False):
    """The entrance of an underground station: glass walls under a flat roof that reaches out over them."""
    buf = bufs["wall_plain"]
    h = b["h"]
    p = shapely.orient_polygons(p)
    prism(buf, p, h - .55, h, WHITE, (.80, .81, .80), under=True)
    for q in polys(p.buffer(-.05).intersection(p)):
        buf.add_walls(shapely.orient_polygons(q.buffer(.08, join_style="mitre")), h - .5, h - .12, (.36, .40, .43))
    if far:
        return
    f = Frame(p)
    for q in polys(p.buffer(-min(1.4, f.w * .16), join_style="mitre")):
        q = shapely.orient_polygons(q)
        for ring in [q.exterior, *q.interiors]:
            e = np.asarray(ring.coords)
            for a, c in zip(e[:-1], e[1:]):
                long = np.linalg.norm(c - a)
                if long < .5:
                    continue
                d, m = (c - a) / long, max(1, round(long / 2.4))
                out = np.array([d[1], -d[0]])
                open_ = abs(d @ f.d) < .5 and long > 3  # people walk in at the ends
                for i in range(m):
                    s, t = a + (c - a) * i / m, a + (c - a) * (i + 1) / m
                    if not open_:
                        buf.add_faces([(*s, .15), (*t, .15), (*t, h - .55), (*s, h - .55)], [(0, 1, 2, 3), (3, 2, 1, 0)], tuple(x * (1.04 if i % 2 else .97) for x in GLASS))
                    bar(buf, (*s, 0), (*s, h - .5), .07, STEEL_POST, 4)
                    if not open_:
                        for z in (.15, h * .55):
                            bar(buf, (*(s + out * .02), z), (*(t + out * .02), z), .045, STEEL_POST, 3)
        # the stairs, dark, going down
        g = Frame(q)
        buf.add_poly(shapely.orient_polygons(g.rect(-.36 * g.l, .36 * g.l, -.28 * g.w, .28 * g.w)), .19, (.16, .17, .18))


def platforms(bufs, b, p, far=False, tracks=()):
    """A station up on a viaduct: a hall below, and platforms open to the sides beside the tracks, under an arched roof.
    `tracks`: [(line, height)] through it, where they are known."""
    buf = bufs["wall_plain"]
    p = shapely.orient_polygons(p)
    f = Frame(p)
    if tracks:  # along the rails
        t = max(tracks, key=lambda x: x[0].length)[0].coords
        d = np.asarray(t[-1]) - np.asarray(t[0])
        d /= max(np.linalg.norm(d), 1e-6)
        r = largest(p, d)
        if r:
            _, f.c, f.l, f.w, f.d, f.n = *r, d, np.array([-d[1], d[0]])
    z = min((h for _, h in tracks), default=max(5.5, min(b["h"] - 7, 12) if b["h"] > 12 else 7))
    edge = z + 1.05  # of the platform, level with the floor of a train
    if z > 4:
        low = shapely.orient_polygons(p)
        bufs["wall_civic"].add_walls(low, 0, z - 1.4, (.86, .86, .84))
        bufs["roof"].add_poly(low, z - 1.4, FLAT_ROOF[1])
    shelf = p
    for line, _ in tracks:
        shelf = shelf.difference(line.buffer(1.75, cap_style="flat"))
    for q in polys(shelf):
        prism(buf, q, max(0, z - 1.4), edge, (.72, .72, .70), (.70, .69, .66))
        if tracks and not far:
            for line, _ in tracks:  # the yellow line
                for s in (-2.3, 2.3):
                    k = line.offset_curve(s).intersection(q)
                    for part in getattr(k, "geoms", [k]):
                        if part.geom_type == "LineString" and part.length > 3:
                            buf.add_poly(shapely.orient_polygons(max(polys(part.buffer(.1, cap_style="flat")), key=lambda x: x.area)), edge + .03, (.84, .66, .16)) if part.buffer(.1).area > 1 else None
    x, y = f.l / 2, f.w / 2
    roof = edge + 4.4
    for s in (-1, 1):  # a low wall and glass along the outer edge
        f.box(buf, -x + .3, x - .3, s * (y - .25) - .12, s * (y - .25) + .12, edge, edge + 1.5, WHITE)
        for t in np.linspace(-x + 1, x - 1, max(2, round(f.l / (24 if far else 9)))):
            c = f.at(t, s * (y - .5))
            buf.add_walls(shapely.orient_polygons(shapely.Point(c).buffer(.28, quad_segs=1)), edge, roof + .4, STEEL_POST)
    wide = f.w
    vault(buf, f, -x, x, -y - .8, y + .8, roof, min(3.6, .16 * wide), (.72, .75, .77), far, False, (.62, .62, .61))
    if not far:
        for s in (-1, 1):
            f.box(buf, -x, x, s * (y + .8) - .1, s * (y + .8) + .1, roof - .35, roof + .12, (.36, .46, .52))
        for t in np.arange(-x, x + .1, max(8, f.l / 16)):
            row = [(-1, 0), (-.6, .64), (0, 1), (.6, .64), (1, 0)]
            for (a0, u0), (a1, u1) in zip(row, row[1:]):
                k = min(3.6, .16 * wide)
                bar(buf, (*f.at(t, a0 * (y + .8)), roof + k * u0 + .03), (*f.at(t, a1 * (y + .8)), roof + k * u1 + .03), .15, (.58, .62, .64), 3)


def carpark(bufs, b, p, far=False):
    """Open floors: a dark inside with a parapet round each deck."""
    wall = hex_rgb(b["c"]) if b.get("c") else (.80, .79, .75)
    p = shapely.orient_polygons(p)
    floors = max(2, int(max(b["h"], 6) // 2.9))
    inner = p.buffer(-.7, join_style="mitre")
    top = floors * 2.9
    for q in polys(inner):
        bufs["wall_dark"].add_walls(shapely.orient_polygons(q), 0, top, (.09, .09, .095))
    edge = polys(p.difference(inner))
    for k in range(1, floors + 1):
        z = k * 2.9
        bufs["wall_plain"].add_walls(p, z - .35, z + 1, wall)
        for q in edge:
            q = shapely.orient_polygons(q)
            bufs["wall_plain"].add_poly(q, z + 1, wall)
            bufs["wall_plain"].add_poly(q, z - .35, wall, down=True)
    bufs["roof"].add_poly(p, top, FLAT_ROOF[0])


def fuel(bufs, b, p, far=False):
    """A petrol station: a white roof with a coloured band on posts, and pumps on their islands below."""
    buf = bufs["wall_plain"]
    p = shapely.orient_polygons(p)
    band = hex_rgb(b["c"]) if b.get("c") else seed(p).choice([(.70, .16, .13), (.10, .34, .60), (.08, .42, .34), (.86, .62, .12)])
    h = min(max(b["h"], 5.4), 7)
    prism(buf, p, h - .9, h, WHITE, under=True)
    buf.add_walls(shapely.orient_polygons(p.buffer(.06, join_style="mitre")), h - .72, h - .2, band)
    if far:
        return
    f = Frame(p)
    across, along = max(1, min(4, round(f.w / 9))), max(1, min(8, round(f.l / 9)))
    for j in range(across):
        y = f.w * ((j + .5) / across - .5)
        for i in range(along):
            x = f.l * ((i + .5) / along - .5)
            prism(buf, shapely.orient_polygons(f.rect(x - 2.4, x + 2.4, y - .55, y + .55)), 0, .18, (.70, .70, .67))
            for s in (-1.1, 1.1):
                q = shapely.orient_polygons(f.rect(x + s - .42, x + s + .42, y - .28, y + .28))
                prism(buf, q, .18, 1.5, band)
                prism(buf, q, 1.5, 2.05, WHITE)
            buf.add_walls(shapely.orient_polygons(f.rect(x - .2, x + .2, y - .2, y + .2)), .18, h - .9, WHITE)


# --- towers and tanks ---

def turned(p):
    return np.asarray(p.centroid.coords[0]), math.sqrt(p.area / math.pi)


def water_tower(bufs, b, p, far=False):
    c, r = turned(p)
    h = b["h"] if b["h"] > 12 else max(18, 5 * r)
    deep = min(r * 1.5, h * .35)
    lathe(bufs["wall_plain"], c, [(r * .5, 0), (r * .38, (h - deep) * .5), (r * .42, h - deep), (r, h - deep * .62), (r, h - deep * .1), (r * .3, h)],
          hex_rgb(b["c"]) if b.get("c") else (.80, .79, .75), 8 if far else 20)


def lighthouse(bufs, b, p, far=False):
    c, r = turned(p)
    r = min(r, 6)
    h = b["h"] if b["h"] > 8 else max(16, 6 * r)
    n = 5
    prof = [(r * (1 - .42 * k / n), h * .8 * k / n) for k in range(n + 1)]
    lathe(bufs["wall_plain"], c, prof, [WHITE, (.68, .22, .18)] * 2 + [WHITE] if not b.get("c") else hex_rgb(b["c"]), 8 if far else 18)
    q = r * .58
    lathe(bufs["wall_plain"], c, [(q * 1.4, h * .8), (q * 1.4, h * .82), (q * .8, h * .82)], DARK, 12, close=False)
    lathe(bufs["lamp"], c, [(q * .8, h * .82), (q * .8, h * .92)], (.95, .88, .66), 10, close=False)
    lathe(bufs["wall_plain"], c, [(q, h * .92), (0, h)], (.62, .2, .17), 12)


def windmill(bufs, b, p, far=False):
    c, r = turned(p)
    r = min(r, 6)
    h = b["h"] if 7 < b["h"] < 40 else max(11, 3.4 * r)
    buf = bufs["wall_plain"]
    lathe(buf, c, [(r, 0), (r * .62, h * .8)], hex_rgb(b["c"]) if b.get("c") else (.62, .50, .40), 8 if far else 12)
    top = dome(buf, c, r * .68, h * .8, WOOD, far, .1)
    d = np.array([math.cos(seed(p).random() * 6.28), 0])
    d[1] = math.sqrt(1 - d[0] ** 2)
    m = np.array([-d[1], d[0]])
    hub = np.array([*(c + d * r * .9), (h * .8 + top) / 2])
    for k in range(4):
        a = math.pi / 4 + k * math.pi / 2
        way = np.array([*(m * math.cos(a)), math.sin(a)])
        side = np.array([*(m * -math.sin(a)), math.cos(a)]) * h * .07
        tip = hub + way * h * .62
        bar(buf, hub, tip, .14, WOOD, 4)
        s = hub + way * h * .12
        buf.add_faces([s, tip, tip + side, s + side], [(0, 1, 2, 3), (3, 2, 1, 0)], CREAM)


def cooling_tower(bufs, b, p, far=False):
    c, r = turned(p)
    h = b["h"] if b["h"] > 15 else 2.2 * r
    n = 5 if far else 12
    prof = [(r * math.sqrt(.36 + .64 * ((t - .75) / .75) ** 2), h * t) for t in np.linspace(0, 1, n)]
    lathe(bufs["wall_plain"], c, prof, (.78, .78, .76), 12 if far else 32, close=False)
    q = [(a * .95, z) for a, z in prof[-2:]]
    lathe(bufs["wall_plain"], c, [(0, prof[-2][1]), (q[0][0], prof[-2][1])], DARK, 12 if far else 32)


def tank(bufs, b, p, far=False):
    c, r = turned(p)
    h = b["h"] if b["h"] > 2 else 8
    lathe(bufs["wall_plain"], c, [(r, 0), (r, h * .94), (0, h * .94 + r * .12)], hex_rgb(b["c"]) if b.get("c") else (.84, .85, .84), 10 if far else 24)


DRAW = {"church": church, "orthodox": orthodox, "mosque": mosque, "gopuram": gopuram, "shikhara": shikhara, "chinese": chinese, "japanese": japanese,
        "wat": wat, "stupa": stupa, "tiers": tiers, "gurdwara": gurdwara, "synagogue": synagogue, "stadium": stadium, "stand": stand, "hall": hall,
        "entrance": way_down, "platforms": platforms, "carpark": carpark, "fuel": fuel, "water_tower": water_tower, "lighthouse": lighthouse, "windmill": windmill,
        "cooling_tower": cooling_tower, "tank": tank}

from public import DRAW as PUBLIC  # noqa: E402  (it builds on what is above)

DRAW |= PUBLIC
