"""The roads that bus lines drive along, from OpenStreetMap, for a country whose bus service gives only the stops:

    python bus/lines.py area.osm.pbf -o out

roads.json: {"format": 1, "roads": {"14": [<encoded polyline>, ...]}}, one for each direction. index.json is what the app's
other bus files have (publish.py), so the server needs nothing new. A line with a hole in it is left out.
"""
import argparse
import json
import math
import pathlib
from collections import defaultdict
from datetime import datetime, timezone

import osmium

HOLE = 600  # metres that may be missing between two pieces of road, crossed in a straight line,
MISSING = .05  # and this part of the whole way
CLOSE = 2.5  # metres a point may be off, to leave out the points on a straight piece


def metres(a, b):
    return math.hypot((a[0] - b[0]) * math.cos(math.radians(a[1])), a[1] - b[1]) * 111_320


def chain(ways):
    """One line out of the pieces of road in driving order; each is [(node, lon, lat), ...]. None when a piece is missing."""
    out, missing = [], 0
    for i, w in enumerate(ways):
        after = {n[0] for n in ways[i + 1]} if i + 1 < len(ways) else set()
        if len(w) > 3 and w[0][0] == w[-1][0]:  # a roundabout: only the part between where the bus comes in and leaves
            ring = w[:-1]
            start = next((k for k, n in enumerate(ring) if out and n[0] == out[-1][0]), None)
            if start is None:
                start = min(range(len(ring)), key=lambda k: metres(out[-1][1:], ring[k][1:])) if out else 0
            ring = ring[start:] + ring[:start]
            leave = next((k for k, n in enumerate(ring) if k and n[0] in after), len(ring) - 1)
            piece = ring[:leave + 1]
        elif out:
            piece = w if metres(out[-1][1:], w[0][1:]) <= metres(out[-1][1:], w[-1][1:]) else w[::-1]
        else:
            piece = w[::-1] if w[0][0] in after else w
        if out:
            hole = metres(out[-1][1:], piece[0][1:])
            missing += hole
            if hole > HOLE:
                return None
        out += piece[1:] if out and out[-1][0] == piece[0][0] else piece
    if missing > MISSING * sum(metres(a[1:], b[1:]) for a, b in zip(out, out[1:])):
        return None
    return [n[1:] for n in out] or None


def thin(points):
    """Douglas-Peucker."""
    keep = {0, len(points) - 1}
    todo = [(0, len(points) - 1)]
    while todo:
        a, b = todo.pop()
        k = math.cos(math.radians(points[a][1]))
        dx, dy = (points[b][0] - points[a][0]) * k, points[b][1] - points[a][1]
        n = dx * dx + dy * dy
        far, at = 0, None
        for i in range(a + 1, b):
            x, y = (points[i][0] - points[a][0]) * k, points[i][1] - points[a][1]
            t = min(1, max(0, (x * dx + y * dy) / n)) if n else 0
            d = math.hypot(x - t * dx, y - t * dy) * 111_320
            if d > far:
                far, at = d, i
        if far > CLOSE:
            keep.add(at)
            todo += [(a, at), (at, b)]
    return [points[i] for i in sorted(keep)]


def encode(points):
    out, before = [], (0, 0)
    for lon, lat in points:
        now = (round(lat * 1e5), round(lon * 1e5))
        for v in (now[0] - before[0], now[1] - before[1]):
            v = ~(v << 1) if v < 0 else v << 1
            while v >= 32:
                out.append(chr((32 | (v & 31)) + 63))
                v >>= 5
            out.append(chr(v + 63))
        before = now
    return "".join(out)


def lines(pbf):
    """{number: [points, ...]}, and the numbers left out."""
    routes, wanted = [], set()
    for r in osmium.FileProcessor(pbf, osmium.osm.RELATION):
        no = r.tags.get("ref", "").strip()
        if r.tags.get("route") == "bus" and no and len(no) <= 10:
            ways = [m.ref for m in r.members if m.type == "w" and not m.role.startswith(("platform", "stop"))]
            routes.append((no, ways))
            wanted.update(ways)
    roads = {}
    for w in osmium.FileProcessor(pbf, osmium.osm.NODE | osmium.osm.WAY).with_locations():
        if w.is_way() and w.id in wanted:
            roads[w.id] = [(n.ref, n.location.lon, n.location.lat) for n in w.nodes if n.location.valid()]
    out, left = defaultdict(list), []
    for no, ways in routes:
        found = [roads[w] for w in ways if len(roads.get(w, ())) > 1]
        points = chain(found) if found and len(found) == len(ways) else None
        if points and len(points) > 1:
            out[no].append(points)
        else:
            left.append(no)
    return out, left


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("pbf")
    ap.add_argument("-o", "--out", type=pathlib.Path, required=True)
    a = ap.parse_args()
    found, left = lines(a.pbf)
    roads = {no: [encode(thin(p)) for p in ways] for no, ways in sorted(found.items())}
    total = sum(map(len, roads.values()))
    print(f"{total} ways of {len(roads)} bus lines; {len(left)} with a hole: {' '.join(sorted(set(left)))}")
    if total < 3 * len(left) or not total:
        raise SystemExit("too many lines are broken: nothing is published")
    every = [p for ways in found.values() for points in ways for p in points]
    box = [min(p[0] for p in every), min(p[1] for p in every), max(p[0] for p in every), max(p[1] for p in every)]
    a.out.mkdir(parents=True, exist_ok=True)
    text = json.dumps({"format": 1, "roads": roads}, separators=(",", ":"))
    (a.out / "roads.json").write_text(text)
    (a.out / "index.json").write_text(json.dumps({
        "format": 1, "made": int(datetime.now(timezone.utc).strftime("%Y%m%d")), "attribution": "© OpenStreetMap contributors (ODbL)",
        "areas": [{"name": "roads", "file": "roads.json", "box": [round(x, 5) for x in box], "until": 20991231, "live": False, "bytes": len(text)}],
    }, separators=(",", ":")))
