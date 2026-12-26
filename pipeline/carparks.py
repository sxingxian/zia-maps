"""Open car parks: their ground, and the bays painted on it.

OpenStreetMap has most of the lanes of a car park but seldom its ground, so a lot between housing blocks came out as a
lane through a lawn. HDB publishes the outlines of its car parks; where there is none, the bays that fit beside a lane
make the ground. Which bays there really are is in no open data: ours are the usual size, wherever one fits.
"""
import re

import numpy as np
import shapely
from shapely.geometry import Polygon

BAY, DEEP = 2.4, 4.8  # a bay's width and depth, in metres
# How far from the middle of the lane a row may start, best first: lanes are not always drawn in the middle
HALF = (3.1, 2.6, 3.7, 4.4)
REACH = HALF[0] + DEEP + .2


def inside(outlines, lanes):
    """HDB's outlines are loose lines: the ground is what they close in around a lane, less the islands in it."""
    if not outlines or not lanes:
        return []
    ink = shapely.union_all(shapely.buffer(np.array(outlines, dtype=object), .3, quad_segs=1))  # small breaks close
    holes = [Polygon(r).buffer(.3, join_style="mitre") for p in getattr(ink, "geoms", [ink]) for r in p.interiors]
    lane = shapely.STRtree(lanes)
    faces, rest = [], []
    for h in holes:
        long = sum(lanes[k].intersection(h).length for k in lane.query(h, predicate="intersects"))
        (faces if h.area > 60 and long > 5 else rest).append(h)
    islands = shapely.STRtree(rest)
    out = []
    for f in faces:
        cut = [rest[k] for k in islands.query(f, predicate="contains") if 3 < rest[k].area < 800]
        out.append(f.difference(shapely.union_all(cut)) if cut else f)
    return out


def bays(lanes, room, no):
    """Rows of bays along both sides of the lanes: [[bay, ...], ...], each bay its 4 corners, lane side first.
    `room`: where a bay may lie. `no`: shapes it may not touch, many small ones."""
    boxes, row, try_, nth = [], [], [], []
    for k, line in enumerate(lanes):
        n = int((line.length - .6) // BAY)
        if n < 1:
            continue
        at = (line.length - n * BAY) / 2 + BAY * (np.arange(n) + .5)
        a, q, b = (shapely.get_coordinates(shapely.line_interpolate_point(line, np.clip(at + s, 0, line.length))) for s in (-BAY / 2, 0, BAY / 2))
        d = b - a
        long = np.linalg.norm(d, axis=1)
        straight = long > BAY * .985  # no bays in a sharp bend
        at, q, d = np.flatnonzero(straight), q[straight], d[straight] / long[straight, None]
        for side in (1, -1):
            for t, half in enumerate(HALF):
                m = np.column_stack((-d[:, 1], d[:, 0])) * side
                a, b = q - d * BAY / 2 + m * half, q + d * BAY / 2 + m * half
                boxes.append(np.stack((a, b, b + m * DEEP, a + m * DEEP), axis=1))
                row += [2 * k + (side > 0)] * len(at)
                try_ += [t] * len(at)
                nth += list(at)
    if not row:
        return []
    c, row, try_, n = np.concatenate(boxes), np.array(row), np.array(try_), np.array(nth)
    slim = shapely.buffer(shapely.polygons(c), -.12, join_style="mitre")
    # Against one shape for a whole country, each bay takes as long as that shape has rings, which is hours in all.
    # So the bays are looked up from each part of the ground and each thing in the way.
    tree = shapely.STRtree(slim)
    ok = np.zeros(len(slim), bool)
    ok[tree.query(shapely.get_parts(room), predicate="covers")[1]] = True
    ok[tree.query(np.array(no, dtype=object), predicate="intersects")[1]] = False
    fits = np.zeros((2 * len(lanes), len(HALF)), int)
    np.add.at(fits, (row[ok], try_[ok]), 1)
    ok &= try_ == fits.argmax(axis=1)[row]  # of each side of a lane, the row with the most bays
    c, row, slim, n = c[ok], row[ok], slim[ok], n[ok]
    # two lanes may both want a place: the first one has it
    a, b = shapely.STRtree(slim).query(slim, predicate="intersects")
    keep = np.ones(len(c), bool)
    for x, y in zip(*(v[np.lexsort((b[a > b], a[a > b]))] for v in (a[a > b], b[a > b]))):
        if keep[y]:
            keep[x] = False
    c, row, n = c[keep], row[keep], n[keep]
    d = c[:, 1] - c[:, 0]
    bent = (d[1:] * d[:-1]).sum(axis=1) < BAY ** 2 * .97
    out = np.split(c, np.flatnonzero((np.diff(n) != 1) | (np.diff(row) != 0) | bent) + 1) if len(c) else []
    return [r for r in out if len(r) > 2]  # one or two alone are a corner, not parking


def lay_out(aisles, lanes, parks, outlines, solid, roads, paths):
    """The ground of every open car park, and its rows of bays.
    aisles: lanes known to have parking. lanes: other service roads, with bays only on ground known to be a car park.
    solid: the buildings, as one shape. roads, paths: their ground, a shape each."""
    known = shapely.union_all([*parks, *inside(outlines, aisles + lanes)])
    beside = shapely.union_all(shapely.buffer(np.array(aisles, dtype=object), REACH, cap_style="flat")) if aisles else Polygon()
    room = known.union(beside.difference(known.buffer(REACH)))
    drive = [g.buffer(HALF[1] - .15, cap_style="flat") for g in aisles + lanes]
    rows = bays(aisles + lanes, room, [*shapely.buffer(shapely.get_parts(solid), .4), *drive, *roads, *paths])
    filled = shapely.union_all([Polygon(np.vstack((r[:, 0], r[-1:, 1], r[-1:, 2], r[::-1, 3]))).buffer(.3, join_style="mitre") for r in rows])
    return shapely.union_all([known, filled]).difference(solid), rows


def lines(row):
    """What is painted for a row of bays: a line between every two, and one along the back."""
    return [r[[0, 3]] for r in row] + [row[-1][[1, 2]], np.vstack((row[:, 3], row[-1:, 2]))]


def decked(t, area):
    """Is this building a multistorey car park? Few carry the whole set of tags."""
    if t.get("parking") == "multi-storey":
        return True
    if t.get("parking") is not None or area < 400:  # underground, on a roof, or a garage for one car
        return False
    return (t.get("building") in ("parking", "carpark", "car_park", "garage", "garages") or t.get("amenity") == "parking"
            or bool(re.search(r"multi-?\s?stor(e?y|ied) (car ?park|parking)", t.get("name", ""), re.I)))
