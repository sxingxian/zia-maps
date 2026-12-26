"""Plain shapes for a few kinds of building that a box cannot show: big wheels, planted towers and glass domes.

They follow from what is mapped (place, size, height), not from anybody's drawings, and stay simple on purpose.
"""
import math

import numpy as np
import shapely
from shapely.geometry import Point

# from afar a crown is one dark bowl, so it gets a lighter colour there
CROWN_FAR = (.72, .50, .63)
STEEL, WHITE, STEM, CROWN, GLASS = (.80, .81, .82), (.90, .91, .91), (.34, .46, .28), (.52, .30, .46), (.50, .66, .70)


def bar(buf, a, b, r, col, sides=5):
    """A round-ish bar between two points in space."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    d = b - a
    d /= max(np.linalg.norm(d), 1e-6)
    u = np.cross(d, (0, 0, 1) if abs(d[2]) < .9 else (1, 0, 0))
    u /= np.linalg.norm(u)
    v = np.cross(d, u)
    ring = [r * (u * math.cos(t) + v * math.sin(t)) for t in np.arange(sides) * 2 * math.pi / sides]
    buf.add_faces([*[a + q for q in ring], *[b + q for q in ring]], [(k, (k + 1) % sides, sides + (k + 1) % sides, sides + k) for k in range(sides)], col)


def wheel(bufs, footprint, low, high, far=False):
    """A big wheel in the plane of its long footprint. `far`: here and below, for the levels seen from afar."""
    q = np.asarray(footprint.minimum_rotated_rectangle.exterior.coords[:4])
    if np.linalg.norm(q[1] - q[0]) < np.linalg.norm(q[2] - q[1]):
        q = np.roll(q, -1, axis=0)
    d = (q[1] - q[0]) / np.linalg.norm(q[1] - q[0])
    m = np.array([-d[1], d[0]])
    c, r, z = q.mean(axis=0), (high - low) / 2 - 2, (high + low) / 2
    buf = bufs["wall_plain"]
    n = 56
    at = lambda t, s, k=1: (*(c + d * math.cos(t) * r * k + m * s), z + math.sin(t) * r * k)
    turn = np.arange(n) * 2 * math.pi / n
    if far:
        turn = turn[::2]
        for t, u in zip(turn, np.roll(turn, -1)):
            bar(buf, at(t, 0), at(u, 0), 1.7, WHITE, 3)
        for t in turn[::2]:
            bar(buf, at(t, 0), (*c, z), .4, STEEL, 3)
        for s in (-1, 1):
            for e in (-1, 1):
                bar(buf, (*(c + m * s * 9), z), (*(c + m * s * 24 + d * e * 17), 0), 1.6, WHITE, 3)
        return
    for t, u in zip(turn, np.roll(turn, -1)):
        for s in (-1.6, 1.6):
            bar(buf, at(t, s), at(u, s), .55, WHITE, 4)
        bar(buf, at(t, -1.6), at(t, 1.6), .25, WHITE, 3)
    for t in turn[::2]:
        bar(buf, at(t, 0, .985), (*c, z), .13, STEEL, 3)
        o = np.array(at(t, 0, 1.03))
        for s in (0,):  # a cabin
            box = shapely.box(-3.4, -1.9, 3.4, 1.9)
            pts = [np.array([*(o[:2] + d * x * .55 + m * y * 1.6), o[2]]) for x, y in list(box.exterior.coords)[:4]]
            lo, hi = [p - (0, 0, 1.5) for p in pts], [p + (0, 0, 1.5) for p in pts]
            buf.add_faces([*lo, *hi], [(k, (k + 1) % 4, 4 + (k + 1) % 4, 4 + k) for k in range(4)] + [(4, 5, 6, 7), (3, 2, 1, 0)], (.34, .44, .50))
    bar(buf, (*(c - m * 9), z), (*(c + m * 9), z), 1.7, STEEL, 8)
    for s in (-1, 1):
        for e in (-1, 1):
            bar(buf, (*(c + m * s * 9), z), (*(c + m * s * 24 + d * e * 17), 0), 1.35, WHITE, 8)


def planted_tower(bufs, c, r, h, crown, far=False):
    """A tall planted trunk that opens like a tree."""
    n = 7 if far else 14
    buf, lit = bufs["wall_plain"], bufs["lamp"]
    turn = np.arange(n) * 2 * math.pi / n
    dirs = np.column_stack((np.cos(turn), np.sin(turn)))
    rings = [(0, r * 1.25), (h * .12, r), (h * .62, r * .8), (h * .74, r * .95)]
    for (z0, r0), (z1, r1) in zip(rings, rings[1:]):
        buf.add_faces([*[(*(c + q * r0), z0) for q in dirs], *[(*(c + q * r1), z1) for q in dirs]],
                      [(k, (k + 1) % n, n + (k + 1) % n, n + k) for k in range(n)], tuple(k * 1.3 for k in STEM) if far else STEM)
    if far:  # the crown as one bowl
        dim = tuple(k * .8 for k in CROWN_FAR)
        low, high = [(*(c + q * r * .85), h * .6) for q in dirs], [(*(c + q * crown), h) for q in dirs]
        lit.add_faces([*low, *high], [(k, (k + 1) % n, n + (k + 1) % n, n + k) for k in range(n)], CROWN_FAR)
        lit.add_faces([*high, (*c, h * .84)], [(k, (k + 1) % n, n) for k in range(n)], dim)
        return
    # branches: they leave the trunk, bend outward and meet a rim
    out = [(h * .60, r * .85), (h * .78, r * 1.15), (h * .90, r + (crown - r) * .5), (h, crown)]
    for q0, q in ((dirs[k], (dirs[k] + dirs[(k + 1) % n]) / 2) for k in range(n)):
        for (z0, r0), (z1, r1) in zip(out, out[1:]):
            bar(lit, (*(c + q0 * r0), z0), (*(c + q0 * r1), z1), .2, CROWN, 3)
        z0, r0 = out[2]
        for s in (q0 * .5 + q * .5, q * 1.02):
            bar(lit, (*(c + q0 * r0), z0), (*(c + s * crown), h), .13, CROWN, 3)
    for z, rr in ((h, crown), (h * .93, r + (crown - r) * .64)):
        for a, b in zip(dirs, np.roll(dirs, -1, axis=0)):
            bar(lit, (*(c + a * rr), z), (*(c + b * rr), z), .17, CROWN, 3)
    buf.add_poly(shapely.orient_polygons(Point(*c).buffer(r * .95)), h * .74, STEM)


def glass_dome(bufs, p, h, far=False):
    """A ribbed glass shell over the whole footprint."""
    p = shapely.orient_polygons(p.convex_hull)
    n = 24 if far else 44
    ring = np.array([p.exterior.interpolate(k / n, normalized=True).coords[0] for k in range(n)])
    c = np.asarray(p.centroid.coords[0])
    steps = 5 if far else 8
    at = lambda k, s: np.array([*(c + (ring[k % n] - c) * math.cos(s / steps * math.pi / 2) ** .8), h * math.sin(s / steps * math.pi / 2)])
    glass = ribs = bufs["wall_plain"]
    for s in range(steps):
        for k in range(n):
            shade = .9 + .14 * (k % 2) if far else .93 + .07 * ((k + s) % 2)
            q = [at(k, s), at(k + 1, s), at(k + 1, s + 1), at(k, s + 1)]
            glass.add_faces(q if s < steps - 1 else q[:3], [(0, 1, 2, 3)] if s < steps - 1 else [(0, 1, 2)], tuple(x * shade for x in GLASS))
    if far:
        return
    for k in range(0, n, 2):
        for s in range(steps):
            bar(ribs, at(k, s) * (1, 1, 1.012), at(k, s + 1) * (1, 1, 1.012), .5, WHITE, 4)
    for s in (3, 5):
        for k in range(n):
            bar(ribs, at(k, s), at(k + 1, s), .16, WHITE, 3)


def sort_out(buildings, wheels):
    """Split [(record, polygon)] into the plain ones and [(kind, middle, what the shape needs)]."""
    out, special = [], []
    towers = [(b, p) for b, p in buildings if b.get("m") == "grass"]
    rest = [(b, p) for b, p in buildings if b.get("m") != "grass"]
    while towers:
        c = towers[0][1].centroid
        mine = [x for x in towers if x[1].centroid.distance(c) < 3]
        towers = [x for x in towers if x[1].centroid.distance(c) >= 3]
        size = lambda p: math.sqrt(p.area / math.pi)
        h = max(b["h"] for b, _ in mine)
        if h < 15:
            rest += mine
            continue
        special.append(("tower", c, (np.asarray(c.coords[0]), max(1.8, min(size(p) for _, p in mine)), h, max(6.5, 1.25 * max(size(p) for _, p in mine)))))
    for w in wheels:
        slices = [(b, p) for b, p in rest if b["h"] > 60 and p.representative_point().within(w.buffer(3))]
        if len(slices) < 6:
            continue
        rest = [x for x in rest if not any(x[1] is p for _, p in slices) and not (x[1].area < 1.1 * w.area and x[1].centroid.distance(w.centroid) < 5)]
        special.append(("wheel", w.centroid, (w, min(b["z0"] for b, _ in slices if b["z0"] > 1), max(b["h"] for b, _ in slices))))
    for b, p in rest:
        if b.get("shell") and p.area > 1500:
            special.append(("dome", p.centroid, (p, b["h"])))
        else:
            out.append((b, p))
    return out, special


DRAW = {"wheel": wheel, "tower": planted_tower, "dome": glass_dome}
