"""How high roads and paths run, and the flyovers, footbridges and ramps that follow from it.

OSM says which ways are bridges and which lies over which (`layer`), but no heights. So: a bridge clears what it
crosses, starts low at its ends, and the roads that lead to it climb no steeper than real ones do.
"""
import heapq, math

import numpy as np
import shapely
from shapely.geometry import LineString, Point, Polygon

STEP = 10  # metres between the points a height is worked out for
CLEAR = 6.0  # metres for each layer a road lies over another
OVER_WATER = {"road": 3.4, "foot": 2.8, "rail": 7.5}  # and the least a railway viaduct has anywhere
END = 1.2  # what a bridge starts with
SLOPE = {"road": .055, "foot": .12, "steps": .55, "rail": .03}
APPROACH = {"road": .055, "foot": .3, "steps": .55, "rail": .03}  # off the bridge: a pavement gets back to the ground soon
LOW = .15  # lower than this is the ground
DEPTH = 1.1  # of a deck
PALE, UNDER, BALLAST, STEEL = (.74, .73, .70), (.52, .51, .49), (.42, .40, .38), (.22, .22, .23)


def dense(line):
    c = [np.asarray(line.coords)[:, :2]][0]
    out = [c[:1]]
    for a, b in zip(c[:-1], c[1:]):
        n = max(1, math.ceil(np.linalg.norm(b - a) / STEP))
        out.append(a + (b - a) * (np.arange(1, n + 1) / n)[:, None])
    return np.vstack(out)


def spread(start, links, rate):
    """The highest each point must be, when a road falls `rate` a metre from every point in `start`."""
    best = dict(start)
    heap = [(-h, k) for k, h in best.items()]
    heapq.heapify(heap)
    while heap:
        h, k = heapq.heappop(heap)
        h = -h
        if h < best[k] - 1e-9:
            continue
        for to, far, kind in links.get(k, ()):
            low = h - far * rate[kind]
            if low > LOW and low > best.get(to, 0) + 1e-6:
                best[to] = low
                heapq.heappush(heap, (-low, to))
    return best


def raise_ways(ways, kind, below, decks=None):
    """Give every way in `ways` its points ("p") and heights ("z"). `below`: [(line, layer)] of all it may cross.

    ways: [{"g", "bridge", "layer", "steps"}]. `decks` = road bridges as (tree, [(point, z, half width)]): a pavement
    on a road bridge lies as high as the road."""
    tree = shapely.STRtree([g for g, _ in below])
    links, need, ends, spans = {}, {}, {}, set()
    key = lambda q: (round(q[0], 1), round(q[1], 1))
    for w in ways:
        w["p"] = dense(w["g"])
        w["k"] = [key(q) for q in w["p"]]
        how = "steps" if w["steps"] else kind
        for a, b, d in zip(w["k"][:-1], w["k"][1:], np.linalg.norm(np.diff(w["p"], axis=0), axis=1)):
            links.setdefault(a, []).append((b, d, how, w["bridge"]))
            links.setdefault(b, []).append((a, d, how, w["bridge"]))
        if w["bridge"]:
            spans.update(w["k"])
        else:
            ends.setdefault("ground", set()).update((w["k"][0], w["k"][-1], *w["k"]))
    first = spans & ends.get("ground", set())
    # how far along the bridge from where it leaves the ground
    far, heap = {k: 0 for k in first}, [(0, k) for k in first]
    while heap:
        d, k = heapq.heappop(heap)
        if d > far[k]:
            continue
        for to, step, _, bridge in links.get(k, ()):
            if bridge and d + step < far.get(to, math.inf):
                far[to] = d + step
                heapq.heappush(heap, (d + step, to))
    for w in ways:
        if not w["bridge"]:
            continue
        top = 0
        for n in tree.query(w["g"], predicate="intersects"):
            g, layer = below[n]
            if layer >= w["layer"]:
                continue
            at = w["g"].intersection(g)
            if at.is_empty or min(at.distance(Point(w["g"].coords[0])), at.distance(Point(w["g"].coords[-1]))) < .5 and w["g"].length > 8:
                continue
            top = CLEAR * w["layer"] + {"foot": -.6, "road": 0, "rail": 1.5}[kind]
            q = at.centroid
            k = w["k"][int(np.argmin(np.hypot(*(w["p"] - (q.x, q.y)).T)))]
            need[k] = max(need.get(k, 0), top)
        top = top or OVER_WATER[kind] + CLEAR * (w["layer"] - 1)
        for k, q in zip(w["k"], w["p"]):
            on = None
            if decks:
                near = decks[0].query(Point(q), predicate="dwithin", distance=9)
                on = max((decks[1][n][1] for n in near if decks[1][n][0].distance(Point(q)) < decks[1][n][2] + 5), default=None)
            h = on + .12 if on else min(top, END + SLOPE[kind] * far.get(k, 1e4))
            need[k] = max(need.get(k, 0), h)
    plain = {k: [(b, d, how) for b, d, how, _ in v] for k, v in links.items()}
    high = spread(need, plain, APPROACH)
    for _ in range(4):  # round the bends off, never below what must be cleared
        high = {k: max(need.get(k, 0) * .97, .5 * h + .5 * sum(high.get(b, 0) for b, _, _ in plain[k]) / len(plain[k]))
                for k, h in high.items()}
    for w in ways:
        w["z"] = np.array([high.get(k, 0) for k in w.pop("k")])


def pieces(way):
    """The way cut into what lies on the ground (lines) and what is raised (points, heights)."""
    p, z = way["p"], way["z"]
    up = z > LOW
    if not up.any():
        return [way["g"]], []
    ground, raised, i = [], [], 0
    seg = up[:-1] | up[1:]
    while i < len(seg):
        j = i
        while j < len(seg) and seg[j] == seg[i]:
            j += 1
        if seg[i]:
            raised.append((p[i:j + 1], z[i:j + 1]))
        else:
            ground.append(LineString(p[i:j + 1]))
        i = j
    return ground, raised


def sides(p, half):
    d = np.diff(p, axis=0)
    d /= np.maximum(np.linalg.norm(d, axis=1), 1e-6)[:, None]
    t = np.vstack([d[:1], d[:-1] + d[1:], d[-1:]])
    t /= np.maximum(np.linalg.norm(t, axis=1), 1e-6)[:, None]
    return np.column_stack((-t[:, 1], t[:, 0])) * half


def tracks(buf, p, m, z):
    """Two rails between two points."""
    for s in (-.72, .72):
        a, b = p + m * (s + .1), p + m * (s - .1)
        buf.add_faces([(*b[0], z[0] + .12), (*b[1], z[1] + .12), (*a[1], z[1] + .12), (*a[0], z[0] + .12)], [(0, 1, 2, 3)], STEEL)


class Decks:
    """Everything raised near a tile."""

    def __init__(self, found):  # [(points, heights, half width, way)]
        self.found = found
        self.areas = [LineString(p).buffer(w, cap_style="flat", join_style="mitre", quad_segs=2) for p, _, w, _ in found]
        self.tree = shapely.STRtree(self.areas)

    def at(self, q, heading=None, spare=0):
        """The raised way under a point, that runs the same way: (height, its number)."""
        best = None
        for n in self.tree.query(q, predicate="dwithin", distance=spare) if spare else self.tree.query(q, predicate="intersects"):
            p, z, _, _ = self.found[n]
            line = LineString(p)
            s = line.project(q)
            a = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
            if heading is not None:
                i = min(max(int(np.searchsorted(a, s)) - 1, 0), len(p) - 2)
                d = p[i + 1] - p[i]
                if abs(d @ heading) < .85 * np.linalg.norm(d):
                    continue
            h = float(np.interp(s, a, z))
            if best is None or h > best[0]:
                best = h, n
        return best

    def draw(self, bufs, tb, busy):
        """`busy`: the roads and rails on the ground, where no pillar can stand."""
        inside = lambda a, b: tb.covers(Point((a + b) / 2))
        for n, (p, z, half, w) in enumerate(self.found):
            m = sides(p, half)
            foot = w["foot"]
            rail_ = w.get("rail")
            top = bufs["paint" if rail_ else "pave" if foot else "road_major" if w["major"] else "road"]
            wall = bufs["wall_plain"]
            z = z + .13 + (n % 7) * .004  # decks that meet do not flicker
            deep = .45 if foot else DEPTH
            rail = 1.1 if foot else .9
            for i in range(len(p) - 1):
                if not inside(p[i], p[i + 1]):
                    continue
                L, R = p[i:i + 2] + m[i:i + 2], p[i:i + 2] - m[i:i + 2]
                (z0, z1) = z[i:i + 2]
                top.add_faces([(*R[0], z0), (*R[1], z1), (*L[1], z1), (*L[0], z0)], [(0, 1, 2, 3)], BALLAST if rail_ else (1, 1, 1))
                if rail_:
                    tracks(top, p[i:i + 2], m[i:i + 2] / half, (z0, z1))
                low = [max(0, h - deep) if w["bridge"] else 0 for h in (z0, z1)]
                if w["bridge"]:
                    wall.add_faces([(*L[0], low[0]), (*L[1], low[1]), (*R[1], low[1]), (*R[0], low[0])], [(0, 1, 2, 3)], UNDER)
                for e, out in ((L, 1), (R, -1)):
                    # no rail where another deck joins this one
                    mid = Point((e[0] + e[1]) / 2 + m[i] / half * out * .4)
                    joined = any(k != n and abs(self.height(k, mid) - (z0 + z1) / 2) < 1.2 for k in self.tree.query(mid, predicate="intersects"))
                    up = 0 if joined or max(z0, z1) < .7 else rail
                    into = -m[i] / half * out * .22
                    a, b = e[0], e[1]
                    face = [(*a, low[0]), (*b, low[1]), (*b, z1 + up), (*a, z0 + up)]
                    wall.add_faces(face, [(3, 2, 1, 0) if out > 0 else (0, 1, 2, 3)], PALE)
                    if up:
                        wall.add_faces([(*(a + into), z0), (*(b + into), z1), (*(b + into), z1 + up), (*(a + into), z0 + up)],
                                       [(0, 1, 2, 3) if out > 0 else (3, 2, 1, 0)], PALE)
                        wall.add_faces([(*a, z0 + up), (*b, z1 + up), (*(b + into), z1 + up), (*(a + into), z0 + up)],
                                       [(3, 2, 1, 0) if out > 0 else (0, 1, 2, 3)], PALE)
            if w["bridge"]:
                self.pillars(bufs["wall_plain"], p, z - deep, half, foot, tb, busy, n)

    def close(self, bufs, tb, outlines):
        """Close the slits between the halves of one bridge, where its outline is mapped."""
        for g in outlines:
            near = [n for n in self.tree.query(g, predicate="intersects") if self.found[n][3]["bridge"] and not self.found[n][3]["foot"]]
            if len(near) < 2:
                continue
            decks = shapely.union_all([self.areas[n] for n in near])
            slit = g.intersection(tb).difference(decks).intersection(decks.buffer(4))
            x0, y0, x1, y1 = slit.bounds if not slit.is_empty else (0, 0, 0, 0)
            for x in np.arange(x0, x1, 20):
                for y in np.arange(y0, y1, 20):  # small pieces, so they follow the slope
                    part = slit.intersection(shapely.box(x, y, x + 20, y + 20))
                    for q in getattr(part, "geoms", [part]):
                        if q.geom_type != "Polygon" or q.area < .5:
                            continue
                        for name, down, drop in (("pave", False, .02), ("wall_plain", True, .6)):
                            buf, at = bufs[name], len(bufs[name].v)
                            buf.add_poly(shapely.orient_polygons(q), 0, UNDER if down else (1, 1, 1), down=down)
                            for k in range(at, len(buf.v)):
                                c = Point(buf.v[k][:2])
                                n = min(near, key=lambda n: self.areas[n].distance(c))
                                buf.v[k] = (*buf.v[k][:2], max(.1, self.height(n, c) + .13 - drop))

    def height(self, n, q):
        p, z, _, _ = self.found[n]
        a = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
        return float(np.interp(LineString(p).project(q), a, z))

    def pillars(self, buf, p, z, half, foot, tb, busy, n):
        line = LineString(p)
        a = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
        gap = 18 if foot else 30
        side = .35 if foot else min(1.1, half * .3)
        for want in np.arange(gap / 2, line.length, gap):
            for off in (0, 4, -4, 8, -8, 11, -11):
                at = want + off
                if not 1 < at < line.length - 1:
                    continue
                c = np.asarray(line.interpolate(at).coords[0])
                h = float(np.interp(at, a, z))
                if h < 1.5 or busy.dwithin(Point(c), side + .5):
                    continue
                if tb.covers(Point(c)):
                    d = np.asarray(line.interpolate(min(at + 1, line.length)).coords[0]) - np.asarray(line.interpolate(at - 1).coords[0])
                    d /= max(np.linalg.norm(d), 1e-6)
                    m = np.array([-d[1], d[0]])
                    box = lambda l, w: shapely.orient_polygons(Polygon([c - d * l - m * w, c + d * l - m * w, c + d * l + m * w, c - d * l + m * w]))
                    head = 0 if foot else 1.3
                    buf.add_walls(box(side * .8, side), 0, h - head, PALE)
                    if head:  # a hammerhead: narrow at the pillar, wide under the deck
                        lo, hi = np.asarray(box(side * .8, side).exterior.coords)[:4], np.asarray(box(side * .8, half * .8).exterior.coords)[:4]
                        buf.add_faces([*[(*q, h - head) for q in lo], *[(*q, h) for q in hi]], [(k, (k + 1) % 4, 4 + (k + 1) % 4, 4 + k) for k in range(4)], PALE)
                break
