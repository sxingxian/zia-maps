"""Building geometry: walls, roofs (flat with a parapet, gabled, hipped, pyramidal, dome) and rooftop plant.

Windows and floor lines are NOT geometry: the phone draws them with a shader per wall material
(wall_<style>), from each wall's position and direction. That keeps tiles small.
"""
import math
import random

import numpy as np
import shapely
from shapely.geometry import Polygon

from geo import STYLES

# Wall palettes per style (sRGB). A building's own building:colour tag wins.
PALETTE = {
    "tower": [(0.55, 0.62, 0.66), (0.62, 0.66, 0.68), (0.50, 0.56, 0.62), (0.60, 0.65, 0.60)],
    "office": [(0.86, 0.84, 0.80), (0.78, 0.76, 0.72), (0.72, 0.74, 0.76), (0.88, 0.86, 0.82)],
    "residential": [(0.90, 0.86, 0.78), (0.86, 0.80, 0.70), (0.92, 0.90, 0.86), (0.84, 0.82, 0.78)],
    "hdb": [(0.94, 0.92, 0.87), (0.91, 0.85, 0.75), (0.81, 0.87, 0.89), (0.89, 0.81, 0.78), (0.85, 0.89, 0.81)],
    "house": [(0.94, 0.92, 0.86), (0.91, 0.84, 0.73), (0.87, 0.78, 0.66), (0.84, 0.86, 0.80), (0.93, 0.88, 0.80)],
    "industrial": [(0.72, 0.74, 0.76), (0.80, 0.80, 0.78), (0.66, 0.70, 0.74)],
    "civic": [(0.93, 0.91, 0.87), (0.87, 0.81, 0.73), (0.82, 0.80, 0.76)],
}
FLAT_ROOF = [(0.56, 0.56, 0.55), (0.62, 0.61, 0.58), (0.50, 0.52, 0.53)]
TILE_ROOF = [(0.64, 0.31, 0.21), (0.58, 0.27, 0.19), (0.70, 0.38, 0.25), (0.36, 0.36, 0.38)]
PLANT = (0.66, 0.66, 0.64)
WALL_MATS = [f"wall_{s}" for s in STYLES]


def hex_rgb(h):
    return tuple(int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))


def seed(p):
    c = p.centroid
    return random.Random(int(c.x * 7.31) ^ int(c.y * 13.7))


def roof_kind(b, p):
    """The roof to build, or 'flat'. Untagged small low houses (shophouses, terraces, landed homes) get pitched roofs."""
    shape = b.get("r")
    if not shape:
        if b["s"] == "house" and b["h"] <= 12 and b["z0"] == 0 and p.area <= 500:
            rect = p.minimum_rotated_rectangle
            sides = _sides(rect)
            shape = "gabled" if sides[0] / max(sides[1], 0.1) > 1.6 else "hipped"
        else:
            return "flat"
    if shape in ("gabled", "hipped", "pyramidal"):
        # built on the bounding rectangle, so only for footprints that nearly fill it
        if p.interiors or p.area < 0.8 * p.minimum_rotated_rectangle.area:
            return "flat"
    if shape == "dome" and p.interiors:
        return "flat"
    return shape if shape in ("gabled", "hipped", "pyramidal", "dome") else "flat"


def _sides(rect):
    c = list(rect.exterior.coords)[:4]
    a = math.dist(c[0], c[1])
    b = math.dist(c[1], c[2])
    return (max(a, b), min(a, b))


def add_building(bufs, b, p, detail):
    """b: building record (h, z0, s, c, rc, r, rh). p: oriented footprint. detail: 'street', 'area' or 'island'."""
    rnd = seed(p)
    style = b["s"] if b["s"] in PALETTE else "office"
    wall_col = hex_rgb(b["c"]) if b.get("c") else rnd.choice(PALETTE[style])
    walls = bufs[f"wall_{style}"]
    h, z0 = b["h"], b["z0"]
    kind = roof_kind(b, p) if detail != "island" else "flat"
    if kind != "flat":
        rh = b.get("rh") or min(0.4 * _sides(p.minimum_rotated_rectangle)[1], 4.0 if kind != "dome" else 12.0)
        rh = max(0.5, min(rh, 0.6 * (h - z0)))
        eave = h - rh
    else:
        eave = h
    walls.add_walls(p, z0, eave, wall_col)
    if z0 > 0.5:
        bufs["roof"].add_poly(p, z0, wall_col, down=True)  # underside of a raised part (bridge, overhang)

    if kind in ("gabled", "hipped", "pyramidal"):
        col = hex_rgb(b["rc"]) if b.get("rc") else rnd.choice(TILE_ROOF)
        _pitched(bufs["roof_pitched"], walls, p, kind, eave, h, col, wall_col)
    elif kind == "dome":
        col = hex_rgb(b["rc"]) if b.get("rc") else rnd.choice(FLAT_ROOF)
        _dome(bufs["roof_pitched"], p, eave, h, col)
    else:
        col = hex_rgb(b["rc"]) if b.get("rc") else rnd.choice(FLAT_ROOF)
        bufs["roof"].add_poly(p, h, col)
        if detail == "street":
            _parapet_and_plant(bufs, walls, b, p, h, wall_col, col, rnd)


def _pitched(roofb, walls, p, kind, eave, top, col, wall_col):
    c = np.asarray(p.minimum_rotated_rectangle.exterior.coords[:4])
    # counter-clockwise, then start at a long side: c0->c1 long
    if (c[1, 0] - c[0, 0]) * (c[2, 1] - c[0, 1]) - (c[1, 1] - c[0, 1]) * (c[2, 0] - c[0, 0]) < 0:
        c = c[::-1]
    if np.linalg.norm(c[1] - c[0]) < np.linalg.norm(c[2] - c[1]):
        c = np.roll(c, -1, axis=0)
    c0, c1, c2, c3 = c
    L = np.linalg.norm(c1 - c0)
    S = np.linalg.norm(c2 - c1)
    d = (c1 - c0) / max(L, 1e-6)
    e = lambda q: (q[0], q[1], eave)
    t = lambda q: (q[0], q[1], top)
    if kind == "pyramidal":
        m = c.mean(axis=0)
        roofb.add_faces([e(c0), e(c1), e(c2), e(c3), t(m)], [(0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4)], col)
        return
    r0 = (c0 + c3) / 2
    r1 = (c1 + c2) / 2
    if kind == "hipped":
        inset = min(S / 2, L / 2 - 0.01)
        r0, r1 = r0 + d * inset, r1 - d * inset
    roofb.add_faces([e(c0), e(c1), t(r1), t(r0)], [(0, 1, 2, 3)], col)
    roofb.add_faces([e(c2), e(c3), t(r0), t(r1)], [(0, 1, 2, 3)], col)
    if kind == "hipped":
        roofb.add_faces([e(c1), e(c2), t(r1)], [(0, 1, 2)], col)
        roofb.add_faces([e(c3), e(c0), t(r0)], [(0, 1, 2)], col)
    else:  # gable ends are wall
        walls.add_faces([e(c1), e(c2), t(r1)], [(0, 1, 2)], wall_col)
        walls.add_faces([e(c3), e(c0), t(r0)], [(0, 1, 2)], wall_col)


def _dome(roofb, p, eave, top, col, steps=6):
    ring = np.asarray(p.exterior.coords[:-1])
    m = np.asarray(p.centroid.coords[0])
    n = len(ring)
    verts, faces = [], []
    for k in range(steps):
        a = (math.pi / 2) * k / steps
        for q in ring:
            xy = m + (q - m) * math.cos(a)
            verts.append((xy[0], xy[1], eave + (top - eave) * math.sin(a)))
    verts.append((m[0], m[1], top))
    for k in range(steps - 1):
        for i in range(n):
            j = (i + 1) % n
            faces.append((k * n + i, k * n + j, (k + 1) * n + j, (k + 1) * n + i))
    apex = len(verts) - 1
    for i in range(n):
        faces.append(((steps - 1) * n + i, (steps - 1) * n + (i + 1) % n, apex))
    roofb.add_faces(verts, faces, col)


def _parapet_and_plant(bufs, walls, b, p, h, wall_col, roof_col, rnd):
    if b["h"] - b["z0"] < 6 or p.area < 80:
        return
    inner = p.buffer(-0.4, join_style="mitre")
    ring = p.difference(inner) if not inner.is_empty else p
    for q in ([ring] if ring.geom_type == "Polygon" else list(getattr(ring, "geoms", []))):
        if q.geom_type != "Polygon" or q.area < 0.5:
            continue
        q = shapely.orient_polygons(q)
        walls.add_walls(q, h, h + 1.0, wall_col)
        bufs["roof"].add_poly(q, h + 1.0, roof_col)
    if b["s"] == "tower" or p.area < 350:
        return
    room = p.buffer(-3)
    if room.is_empty or room.area < 20:
        return
    x0, y0, x1, y1 = room.bounds
    placed = 0
    for _ in range(40):
        if placed >= min(6, int(p.area // 300)):
            break
        cx, cy = rnd.uniform(x0, x1), rnd.uniform(y0, y1)
        sx, sy, sh = rnd.uniform(1.5, 4.5), rnd.uniform(1.5, 4.5), rnd.uniform(1.2, 3.0)
        box = Polygon([(cx - sx / 2, cy - sy / 2), (cx + sx / 2, cy - sy / 2), (cx + sx / 2, cy + sy / 2), (cx - sx / 2, cy + sy / 2)])
        if not room.contains(box):
            continue
        bufs["plant"].add_walls(box, h, h + sh, PLANT)
        bufs["plant"].add_poly(box, h + sh, PLANT)
        placed += 1
