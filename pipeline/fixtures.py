"""What stands along the streets: bus stops, traffic signals, lamp posts, pavilions, benches, playgrounds.

Where bus stops and signals stand, and the way a signal faces, comes from LTA. Pavilions, benches and playgrounds are
OpenStreetMap's. Estimated by us: where lamp posts stand (no open list has them) and every shape, one of each kind.
`paint` holds what is coloured, `lamp` what shines after dark.
"""
import math

import numpy as np
import shapely
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import nearest_points

from buildings import prism

STEEL, DARK, WOOD = (.70, .72, .72), (.10, .11, .12), (.50, .36, .24)
ROOF, GREEN, SEAT, BASE = (.86, .87, .85), (.13, .42, .33), (.80, .42, .16), (.66, .65, .62)
BLUE, GOLD, RED, TEAL = (.16, .42, .66), (.93, .72, .18), (.82, .25, .20), (.20, .62, .58)
WARM, GO, STOP, AMBER = (1, .86, .62), (.10, .80, .35), (.90, .12, .08), (1, .55, .08)
EACH = 32  # metres between lamp posts
UP = 2.0  # half the depth of a bus stop's platform, and a little
HEADS = {"Ground Signal", "Ground Signal (with Green Man +)", "Green Filter Arrow Signal", "RAG", "B-Signal"}
OVERHEAD = {"Overhead Signal", "Ovelhead Signal Centre Median"}  # the second is LTA's own spelling
WALK = {"Pedestrian Signal", "Pedestrian Signal with Intergrated Count Down Timer"}


# --- shapes ---

def left(d):
    return np.array([-d[1], d[0]])


def bar(b, c, d, length, width, z0, z1, col, under=False):
    a, s = d * length / 2, left(d) * width / 2
    prism(b, Polygon([c - a - s, c + a - s, c + a + s, c - a + s]), z0, z1, col, under=under)


def post(b, c, r, z0, z1, col):
    ring = Polygon([(c[0] + r * math.cos(k * math.pi / 3), c[1] + r * math.sin(k * math.pi / 3)) for k in range(6)])
    b.add_walls(ring, z0, z1, col)
    b.add_poly(ring, z1, col)


def hip(b, c, d, r, z0, z1, col, under):
    """A roof with four slopes that meet in a point."""
    n = left(d)
    v = [(*(c + d * s * r + n * t * r), z0) for s, t in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    b.add_faces([*v, (*c, z1)], [(0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4)], col)
    b.add_faces(v, [(3, 2, 1, 0)], under)


def bench(bufs, c, d=np.array([1., 0.])):
    b = bufs["paint"]
    bar(b, c, d, 1.7, .45, .42, .5, WOOD, True)
    for s in (-.65, .65):
        bar(b, c + d * s, d, .1, .4, .09, .42, STEEL)


def bus_stop(bufs, c, d, out):
    """`d` runs along the road and `out` away from it."""
    b = bufs["paint"]
    bar(b, c, d, 12, 3, .09, .24, BASE)
    bar(b, c + out * .2, d, 11, 2.9, 2.72, 2.9, ROOF, True)
    bar(b, c - out * 1.3, d, 11, .12, 2.62, 3.02, GREEN)
    for s in np.linspace(-5, 5, 5):
        post(b, c + d * s + out * 1.25, .08, .24, 2.72, STEEL)
    for s in (-2.6, 0, 2.6):
        bar(b, c + d * s + out * .75, d, 2, .42, .62, .7, SEAT, True)
        bar(b, c + d * s + out * .75, d, .12, .3, .24, .62, STEEL)
    bar(b, c + d * 4.2 + out * 1.1, d, 1.4, .16, .4, 2.4, STEEL)
    bar(bufs["lamp"], c + d * 4.2 + out * 1.05, d, 1.2, .2, .55, 2.25, (.62, .74, .80))
    bar(bufs["lamp"], c - out * .4, d, 9, .16, 2.6, 2.71, (1, .93, .78), True)
    sign = c - d * 6.8 - out * .9
    post(b, sign, .06, .09, 3, STEEL)
    bar(b, sign, d, .55, .07, 2.25, 3, GREEN)
    bar(b, sign, d, .4, .09, 2.55, 2.85, (.95, .95, .93))


def lamp_post(bufs, c, out):
    b, head = bufs["paint"], c - out * 2
    post(b, c, .15, .07, 8.6, STEEL)
    bar(b, (c + head) / 2, out, 2.2, .14, 8.47, 8.6, STEEL, True)
    bar(bufs["lamp"], head, out, 1.3, .5, 8.44, 8.58, WARM, True)
    bar(b, head, out, 1.34, .54, 8.58, 8.7, (.35, .37, .38))


def lights(bufs, c, face, z, small=False):
    """A box with its lenses, green at the bottom, looking towards `face`. North and south go while east and west wait."""
    b, k = bufs["paint"], .75 if small else 1
    go = (abs(face[1]) > abs(face[0])) != small  # who walks crosses the traffic that waits
    bar(b, c, face, .36 * k, .56 * k, z, z + (.75 if small else 1.3), DARK, True)
    lenses = [GO if go else (.03, .20, .09), *([] if small else [(.30, .22, .05)]), (.32, .06, .05) if go else STOP]
    for n, col in enumerate(lenses):
        bar(bufs["lamp"] if col in (GO, STOP) else b, c + face * .2 * k, face, .06, .32 * k, z + .1 + n * .4 * k, z + .1 + (n * .4 + .3) * k, col)


def signal(bufs, c, heads, arm=None):
    """One pole with all its heads [(kind, the way it faces)]. `arm` reaches over the road, for overhead ones."""
    b = bufs["paint"]
    if [k for k, _ in heads] == ["beacon"] * len(heads):  # at a zebra crossing
        post(b, c, .09, .07, 2.7, (.85, .85, .83))
        for z0, z1 in ((.6, 1.1), (1.6, 2.1)):
            post(b, c, .1, z0, z1, DARK)
        post(bufs["lamp"], c, .22, 2.7, 3.1, AMBER)
        return
    post(b, c, .12, .07, 6 if arm is not None else 3.7, STEEL)
    side = {}
    for kind, face in heads:
        if kind == "over":
            end = c + arm * 4.4
            bar(b, (c + end) / 2, arm, 4.4, .14, 5.84, 5.98, STEEL, True)
            lights(bufs, end + face * .2, face, 4.75)
        elif kind != "beacon":
            n = side.setdefault((kind, round(math.degrees(math.atan2(face[1], face[0])) / 45) % 8), 0)
            side[kind, round(math.degrees(math.atan2(face[1], face[0])) / 45) % 8] += 1
            if n < 2:
                lights(bufs, c + face * .3 + left(face) * .6 * n, face, 2.3 if kind == "road" else 2.05, kind == "walk")


def pavilion(bufs, c, d=np.array([1., 0.]), w=5.4):
    b, n = bufs["paint"], left(d)
    bar(b, c, d, w, w, .09, .2, (.70, .66, .60))
    for s in (-.4, .4):
        for t in (-.4, .4):
            bar(b, c + d * s * w + n * t * w, d, .22, .22, .2, 2.7, (.90, .89, .85))
    hip(b, c, d, w * .56, 2.7, 2.7 + w / 4, (.60, .27, .19), (.85, .83, .78))
    for t in (-.24, .24):
        bench(bufs, c + n * t * w, d)


def playground(bufs, c, d, length):
    """A tower with a slide, and swings where there is room."""
    b, n = bufs["paint"], left(d)
    a = c - d * length * .18
    bar(b, a, d, 2, 2, 1.35, 1.5, GOLD, True)
    for s in (-.95, .95):
        for t in (-.95, .95):
            post(b, a + d * s + n * t, .08, .13, 3.2, BLUE)
    hip(b, a, d, 1.25, 3.1, 4.1, RED, RED)
    top, foot = a + d, a + d * 3.8
    both = [(0, 1, 2, 3), (3, 2, 1, 0)]
    b.add_faces([(*(top - n * .35), 1.5), (*(foot - n * .35), .3), (*(foot + n * .35), .3), (*(top + n * .35), 1.5)], both, TEAL)
    for t in (-.38, .38):
        b.add_faces([(*(top + n * t), 1.5), (*(foot + n * t), .3), (*(foot + n * t), .6), (*(top + n * t), 1.85)], both, GOLD)
    if length > 10:
        q = c + d * length * .28
        for s in (-1.7, 1.7):
            for t in (-.35, .35):
                bar(b, q + n * s + d * t, d, .1, .1, .13, 2.4, BLUE)
        bar(b, q, n, 3.5, .12, 2.35, 2.47, BLUE, True)
        for s in (-.8, .8):
            bar(b, q + n * s, n, .5, .22, .6, .66, DARK, True)
            for t in (-.22, .22):
                bar(b, q + n * (s + t), n, .04, .04, .66, 2.35, STEEL)


def fitness(bufs, c, d, length):
    b, n = bufs["paint"], left(d)
    for s in np.arange(-length * .32, length * .33, 2.6)[:5]:
        q = c + d * s
        for t in (-.6, .6):
            post(b, q + n * t, .05, .13, 2.2, GREEN)
        bar(b, q, n, 1.3, .07, 2.13, 2.2, GREEN, True)
        bar(b, q, n, .8, .3, .5, .58, GOLD, True)


# --- where they go ---

def heading(line, at):
    a, b = line.interpolate(max(0, at - 1)), line.interpolate(min(line.length, at + 1))
    d = np.array([b.x - a.x, b.y - a.y])
    return d / max(np.linalg.norm(d), 1e-6)


def edge(asphalt, c, n, far=16):
    """The first point off the asphalt, going along `n`."""
    for s in np.arange(0, far, .4):
        if not asphalt.contains(Point(c + n * s)):
            return c + n * s


def compass(bearing):
    return np.array([math.sin(math.radians(bearing)), math.cos(math.radians(bearing))])


def stops(points, roads, asphalt):
    """[(middle, along the road, away from it)] for bus stops, each beside the road it is on."""
    out = []
    for p in points:
        line = min(roads, key=lambda g: g.distance(p), default=None)
        if line is None or line.distance(p) > 25:
            continue
        at = line.project(p)
        m, d = np.array(line.interpolate(at).coords[0]), heading(line, at)
        n = left(d) if np.dot(np.array(p.coords[0]) - m, left(d)) >= 0 else -left(d)
        e = edge(asphalt, m, n)
        if e is not None:
            out.append((e + n * UP, d if np.dot(left(d), n) > 0 else -d, n))
    return out


def signals(aspects, roads, asphalt):
    """[(pole, heads, arm)] from LTA's single heads [(point, (kind, bearing))]: those at one place share a pole."""
    poles = {}
    for p, (kind, bearing) in aspects:
        kind = "road" if kind in HEADS else "over" if kind in OVERHEAD else "walk" if kind in WALK else "beacon" if kind == "Beacon" else None
        if kind and bearing is not None:
            poles.setdefault((round(p.x, 1), round(p.y, 1)), []).append((kind, bearing))
    out = []
    for at, heads in poles.items():
        p, arm = Point(at), None
        if asphalt.contains(p):  # our road is a little too wide there; one on an island in the middle stays
            q = nearest_points(asphalt.boundary, p)[0]
            if 0 < q.distance(p) < 3:
                p = Point(np.array(q.coords[0]) + (np.array(q.coords[0]) - np.array(at)) / q.distance(p) * .5)
        c, found = np.array(p.coords[0]), []
        line = min(roads, key=lambda g: g.distance(p), default=None)
        for kind, bearing in heads:
            face = compass(bearing)
            if kind == "over":  # LTA gives the way of the arm. It looks at who drives on the left, where the pole is
                if line is None or arm is not None:
                    continue
                m = np.array(line.interpolate(line.project(p)).coords[0])
                arm = face if np.dot(face, m - c) >= 0 else -face
                face = left(arm)
            found.append((kind, face))
        if found:
            out.append((c, found, arm))
    return out


def lamps(roads, asphalt, solid, taken):
    """[(foot, away from the road)] for lamp posts: every EACH metres, on both sides in turn, clear of what stands there."""
    out, tree = [], shapely.STRtree(taken or [Point(1e9, 1e9)])
    for line in roads:
        for k, at in enumerate(np.arange(14, line.length - 6, EACH)):
            n = left(heading(line, at)) * (1 if k % 2 == 0 else -1)
            e = edge(asphalt, np.array(line.interpolate(at).coords[0]), n)
            if e is None:
                continue
            p = Point(e + n * .9)
            if not (asphalt.contains(p) or solid.dwithin(p, .5) or tree.query(p, predicate="dwithin", distance=8).size
                    or any(math.dist(p.coords[0], q) < 17 for q, _ in out)):
                out.append((e + n * .9, n))
    return out
