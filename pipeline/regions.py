"""Split a country into build regions small enough for one GitHub runner.

usage: python pipeline/regions.py COUNTRY.osm.pbf --origin LON LAT [--limit 250000] [--unit 8000]

Counts buildings and roads (by their first node) on a grid of UNIT metres, then splits
256 km squares in four until each holds at most LIMIT of them, or is one UNIT. Empty squares
(open sea) are dropped. Prints the GitHub Actions matrix: one row per region, plus rows for
the island level, which keeps only big features. The island level reads one 256 km square at a
time (16 island tiles across, so squares never cut a tile), packed into jobs of up to
ISLAND_LIMIT features: China's whole-country island job ran its runner out of memory.

Singapore (about 380k buildings and roads) peaked at 3.1 GB on one runner; the default
LIMIT keeps a region near 5 GB, well under the 16 GB of a public repo's runner.
"""
import argparse, json, math, sys
from collections import Counter

import osmium

from geo import ROADS, Proj

MARGIN = 1500  # metres read past each region's edge, so buildings on the edge are whole
TOP = 256_000
ISLAND_LIMIT = 4_000_000  # features per island job; each square is read whole, but filtered hard
# A job may run for 340 minutes. Nearly empty land still takes its time: in Canada, whose jobs ran out of it,
# up to 15 minutes for the area tiles of a 256 km square and 3 for its island tiles.
SQUARES = 12
ISLAND_SQUARES = 60


class Count(osmium.SimpleHandler):
    def __init__(self, proj, unit):
        super().__init__()
        self.p, self.unit, self.cells = proj, unit, Counter()

    def way(self, w):
        t = w.tags
        if not (t.get("building") or t.get("building:part") or t.get("highway") in ROADS):
            return
        try:
            loc = w.nodes[0].location
            if not loc.valid():
                return
        except Exception:
            return
        x, y = self.p(loc.lon, loc.lat)
        self.cells[(math.floor(x / self.unit), math.floor(y / self.unit))] += 1


def split(cells, unit, limit):
    """Quadtree over unit cells -> [(x0, y0, size, weight)] in metres."""
    k = TOP // unit
    tops = {(i // k, j // k) for i, j in cells}
    out = []

    def weight(i0, j0, n):
        return sum(v for (i, j), v in cells.items() if i0 <= i < i0 + n and j0 <= j < j0 + n)

    def go(i0, j0, n):
        w = weight(i0, j0, n)
        if w == 0:
            return
        if w <= limit or n == 1:
            if w > limit:
                print(f"warning: one {unit} m cell holds {w} features (limit {limit})", file=sys.stderr)
            out.append((i0 * unit, j0 * unit, n * unit, w))
            return
        h = n // 2
        for di in (0, h):
            for dj in (0, h):
                go(i0 + di, j0 + dj, h)

    for ti, tj in sorted(tops):
        go(ti * k, tj * k, k)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pbf")
    ap.add_argument("--origin", nargs=2, type=float, required=True)
    ap.add_argument("--limit", type=int, default=600_000)
    ap.add_argument("--unit", type=int, default=8000, help="smallest region; a multiple of the area tile (2 km)")
    a = ap.parse_args()
    assert TOP % a.unit == 0 and a.unit % 2000 == 0, "regions must line up with every tile grid"
    p = Proj(*a.origin)
    c = Count(p, a.unit)
    c.apply_file(a.pbf, locations=True)
    regions = split(c.cells, a.unit, a.limit)
    # Island-rich countries make many small regions: pack them into jobs of up to LIMIT
    # (first fit, biggest first), so the matrix stays under GitHub's 256 jobs.
    jobs = []
    for x0, y0, size, w in sorted(regions, key=lambda r: -r[3]):
        lw, ls = p.inv(x0 - MARGIN, y0 - MARGIN)
        le, ln = p.inv(x0 + size + MARGIN, y0 + size + MARGIN)
        r = {"region": f"{x0} {y0} {x0 + size} {y0 + size}", "bbox": " ".join(f"{v:.5f}" for v in (lw, ls, le, ln))}
        squares = (size / TOP) ** 2
        job = next((j for j in jobs if j["weight"] + w <= a.limit and j["squares"] + squares <= SQUARES), None)
        if job is None:
            job = {"id": f"j{len(jobs):03d}", "lods": "area,street", "weight": 0, "squares": 0, "regions": []}
            jobs.append(job)
        job["weight"] += w
        job["squares"] += squares
        job["regions"].append(r)
    k = TOP // a.unit
    tops = Counter()
    for (i, j), v in c.cells.items():
        tops[(i // k, j // k)] += v
    island = []
    for (ti, tj), w in sorted(tops.items(), key=lambda t: -t[1]):
        x0, y0 = ti * TOP, tj * TOP
        lw, ls = p.inv(x0 - MARGIN, y0 - MARGIN)
        le, ln = p.inv(x0 + TOP + MARGIN, y0 + TOP + MARGIN)
        r = {"region": f"{x0} {y0} {x0 + TOP} {y0 + TOP}", "bbox": " ".join(f"{v:.5f}" for v in (lw, ls, le, ln))}
        job = next((j for j in island if j["weight"] + w <= ISLAND_LIMIT and len(j["regions"]) < ISLAND_SQUARES), None)
        if job is None:
            job = {"id": f"island{len(island):02d}", "lods": "island", "weight": 0, "regions": []}
            island.append(job)
        job["weight"] += w
        job["regions"].append(r)
    rows = jobs + island
    if len(rows) > 250:
        sys.exit(f"{len(rows)} jobs is past GitHub's 256 per matrix: raise --limit")
    print(f"{len(regions)} regions in {len(jobs)} jobs, {len(tops)} island squares in {len(island)} jobs, "
          f"{sum(c.cells.values())} features", file=sys.stderr)
    print("matrix=" + json.dumps(rows))


if __name__ == "__main__":
    main()
