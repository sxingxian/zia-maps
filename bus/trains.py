"""The lines, stations and exits of Singapore's trains, for finding a way with them on the phone:

    python bus/trains.py area.osm.pbf exits.geojson -o out

Lines, the order of their stops and their tracks come from OpenStreetMap; the exits from LTA's list on data.gov.sg, which
also tells whether a station is missing: then nothing is published. Nobody publishes how long a train takes, so that is
worked out from the length of the track.

trains.json: {"format": 1, "stations": [[name, lon, lat, [[exit, lon, lat], ...], [code, ...]], ...],
"lines": [{"id": "NEL", "no": "NE", "name", "colour", "stops": [station, ...], "secs": [from the first stop, ...], "road"}]},
one line for each direction, places in hundred-thousandths of a degree. It is added to the index.json that lines.py wrote.
"""
import argparse
import json
import pathlib
import re
from collections import defaultdict

import osmium

from lines import HOLE, encode, metres, thin

# What stands on the signs, by the map's name of a line. speed: km/h between stops; stop: seconds lost at each
MRT, LRT = {"speed": 62, "stop": 45}, {"speed": 35, "stop": 30}
LINES = {
    "NSL": ("NS", "North South Line", MRT), "EWL": ("EW", "East West Line", MRT), "NEL": ("NE", "North East Line", MRT),
    "CCL": ("CC", "Circle Line", MRT), "DTL": ("DT", "Downtown Line", MRT), "TEL": ("TE", "Thomson-East Coast Line", MRT),
    "BPLRT": ("BP", "Bukit Panjang LRT", LRT), "SKLRT": ("SK", "Sengkang LRT", LRT), "PGLRT": ("PG", "Punggol LRT", LRT),
}
ONE = 250  # metres between the platforms of one station; further apart, as at Tampines, people change through the street
BESIDE = 150  # metres a stop may be from the track
NOT_YET = {"MARINA SOUTH"}  # LTA lists its exits, but no train stops there
CODES = {"OUTRAMPARK": ["EW16", "NE3", "TE17"], "HOUGANG": ["NE14"], "XILIN": ["DT36"]}  # the map has none for these

plain = lambda name: re.split(r" \(| - ", name)[0].strip()  # "Tampines (DT32)", "Sengkang - West Loop Clockwise"
key = lambda name: re.sub(r"[^A-Z0-9]", "", name.upper())
place = lambda p: [round(p[0] * 1e5), round(p[1] * 1e5)]
middle = lambda ps: (sum(p[0] for p in ps) / len(ps), sum(p[1] for p in ps) / len(ps))


def join(ways):
    """One track out of its pieces in order, each turned the way the train goes; None when more is missing than a small hole."""
    out = []
    for i, w in enumerate(ways):
        if out and len(w) > 3 and w[0] == w[-1]:  # a whole ring: from where the train comes in
            k = min(range(len(w)), key=lambda k: metres(out[-1], w[k]))
            w = w[k:] + w[1:k + 1]
        else:
            to = out[-1:] or (ways[i + 1] if i + 1 < len(ways) else [])
            near = lambda p: min((metres(p, q) for q in to), default=0)
            if (near(w[-1]) < near(w[0])) == bool(out):
                w = w[::-1]
        if out and metres(out[-1], w[0]) > HOLE:
            return None
        out += w
    return out or None


def along(track, stops):
    """Metres along the track of each stop, in their order; None when it is not their track."""
    out, begin, gone = [], 0, [0]
    for a, b in zip(track, track[1:]):
        gone.append(gone[-1] + metres(a, b))
    for s in stops:
        best = None
        for i in range(begin, len(track)):
            d = metres(s, track[i])
            if best is None or d < best[0]:
                best = (d, i)
            elif best[0] < BESIDE and d > 1000:
                break  # found, and now far away from it: a loop comes by again
        if best is None or best[0] > BESIDE:
            return None
        out.append(gone[best[1]])
        begin = best[1]
    return out


def fit(track, points, loop):
    """The track with the metres of each stop on it, or None. A loop goes round twice and may begin anywhere."""
    track = fill(track)
    if loop:
        if metres(track[0], track[-1]) > 1500:
            return None
        k = min(range(len(track)), key=lambda k: metres(track[k], points[0]))
        track = (track[k:] + track[:k]) * 2 + [track[k]]
    gone = along(track, points)
    return gone and (track, gone)


def fill(track, step=40):
    """More points on long straight pieces, so that a stop finds one beside it."""
    out = track[:1]
    for a, b in zip(track, track[1:]):
        n = max(1, int(metres(a, b) // step))
        out += [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(1, n + 1)]
    return out


def read(pbf):
    """The routes [(id, colour, [(name, place)], track or None)], and codes {name: [(place, codes)]}."""
    routes, wanted = [], set()
    for r in osmium.FileProcessor(pbf, osmium.osm.RELATION):
        t = r.tags
        if t.get("type") == "route" and t.get("ref") in LINES and "construction" not in t and t.get("route") in ("subway", "light_rail", "monorail"):
            stops = [m.ref for m in r.members if m.type == "n" and m.role.startswith("stop")]
            ways = [m.ref for m in r.members if m.type == "w" and not m.role.startswith("platform")]
            routes.append((r.id, t["ref"], t.get("colour", "#748477"), stops, ways))
            wanted.update(ways)
    want = {n for r in routes for n in r[3]}
    stops, roads, codes = {}, {}, defaultdict(list)
    for o in osmium.FileProcessor(pbf, osmium.osm.NODE | osmium.osm.WAY).with_locations():
        if o.is_node():
            at = (o.location.lon, o.location.lat)
            if o.id in want:
                stops[o.id] = (plain(o.tags.get("name", "")), at)
        elif o.id in wanted or o.tags.get("railway") == "station":
            nodes = [(n.location.lon, n.location.lat) for n in o.nodes if n.location.valid()]
            if o.id in wanted:
                roads[o.id] = nodes
            at = middle(nodes) if nodes else None
        if o.tags.get("railway") in ("station", "stop") and at and o.tags.get("name"):
            codes[key(plain(o.tags["name"]))] += [(at, c) for c in re.findall(r"\b[A-Z]{2}\d{0,2}\b", o.tags.get("ref", ""))]
    out = []
    for i, ref, colour, its, ways in routes:
        pieces = [roads[w] for w in ways if len(roads.get(w, ())) > 1]
        out.append((i, ref, colour, [stops[s] for s in its if s in stops], join(pieces) if pieces and len(pieces) == len(ways) else None))
    return out, codes


def build(routes, codes, exits):
    """exits: [(name of the station, exit, place)]. Returns the file, and what is wrong."""
    wrong, groups = [], []  # groups: [name, [place of each platform]]
    def station(name, at):
        near = [g for g in groups if g[0] == name and metres(middle(g[1]), at) < ONE]
        if near:
            near[0][1].append(at)
            return groups.index(near[0])
        groups.append([name, [at]])
        return len(groups) - 1
    lines = []
    for i, ref, colour, stops, track in sorted(routes, key=lambda r: (list(LINES).index(r[1]), r[0])):
        no, name, how = LINES[ref]
        if len(stops) < 3:
            wrong.append(f"{ref} {i} has only {len(stops)} stops")
            continue
        its = [station(*s) for s in stops]
        points = [s[1] for s in stops]
        # a loop goes on where it began: twice round, so that every ride on it is one piece
        if its[0] == its[-1] and len(set(its)) == len(its) - 1:
            its, points = its[:-1], points[:-1]
            loop = True
        else:
            loop = ref == "CCL" and metres(points[0], points[-1]) < 1500 and len(set(its)) == len(its)
        if loop:
            its, points = its * 2, points * 2
        # its own track, or that of the same line the other way: some are mapped backwards or with a gap
        tracks = [track] + [r[4] for r in routes if r[1] == ref and r[0] != i]
        track, gone = next((f for t in tracks if t for way in (t, t[::-1]) if (f := fit(way, points, loop))), (None, None))
        if not gone:
            print(f"  {ref} {i}: no track where its stops are, drawn from stop to stop")
            gone = [0]
            for a, b in zip(points, points[1:]):
                gone.append(gone[-1] + metres(a, b) * 1.08)
        secs = [0]
        for a, b in zip(gone, gone[1:]):
            secs.append(secs[-1] + how["stop"] + (b - a) / 1000 / how["speed"] * 3600)
        lines.append({"id": ref, "no": no, "name": name, "colour": colour, "stops": its, "secs": [round(s) for s in secs],
                      **({"road": encode(thin(track))} if track else {})})
        n = len(its) // 2 if loop else len(its) - 1
        print(f"  {no} {groups[its[0]][0]} > {groups[its[n]][0]}{' (loop)' if loop else ''}: {n + (not loop)} stops, {gone[n] / 1000:.1f} km, {secs[n] / 60:.0f} min")

    doors, left = defaultdict(list), set()
    by_name = defaultdict(list)
    for i, g in enumerate(groups):
        by_name[key(g[0])].append(i)
    for name, door, at in exits:
        short = key(re.sub(r" (MRT|LRT) STATION$", "", name))
        its = by_name.get(short) or [i for i, g in enumerate(groups) if metres(middle(g[1]), at) < 500 and re.match(r"[A-Z]{2}\d", name)]
        if not its:
            left.add(name)
            continue
        doors[min(its, key=lambda i: metres(middle(groups[i][1]), at))].append([door, *place(at)])
    wrong += [f"{n} is on no line" for n in sorted(left) if re.sub(r" (MRT|LRT) STATION$", "", n) not in NOT_YET]
    stations = []
    for i, (name, ps) in enumerate(groups):
        at = middle(ps)
        its = sorted({c for p, c in codes.get(key(name), []) if metres(p, at) < 500})
        its = its or CODES.get(key(name), [])
        stations.append([name, *place(at), sorted(doors[i]), its])
        if not name or not its:
            print(f"  {name or 'a stop without a name'} has no code")
        if not doors[i]:
            print(f"  {name} has no exits")
    if (n := sum(not s[3] for s in stations)) > len(stations) / 20:
        wrong.append(f"{n} stations have no exits")
    for ref in LINES:
        if sum(l["id"] == ref for l in lines) < 2:
            wrong.append(f"{ref} does not go both ways")
    return {"format": 1, "stations": stations, "lines": lines}, wrong


def exits_of(geojson):
    return [(f["properties"]["STATION_NA"], re.sub(r"^Exit\s*", "", f["properties"]["EXIT_CODE"] or "", flags=re.I).strip()[:3], tuple(f["geometry"]["coordinates"][:2]))
            for f in geojson["features"]]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("pbf")
    ap.add_argument("exits", type=pathlib.Path)
    ap.add_argument("-o", "--out", type=pathlib.Path, required=True)
    a = ap.parse_args()
    found, wrong = build(*read(a.pbf), exits_of(json.loads(a.exits.read_text())))
    print(f"{len(found['stations'])} stations with {sum(len(s[3]) for s in found['stations'])} exits, {len(found['lines'])} lines, each way counted")
    if wrong:
        raise SystemExit("nothing is published:\n  " + "\n  ".join(wrong))
    text = json.dumps(found, separators=(",", ":"), ensure_ascii=False)
    (a.out / "trains.json").write_text(text, encoding="utf-8")
    index = json.loads((a.out / "index.json").read_text())
    index["attribution"] += ", LTA MRT Station Exit (data.gov.sg, Singapore Open Data Licence)"
    index["areas"].append({**index["areas"][0], "name": "trains", "file": "trains.json", "bytes": len(text.encode())})
    (a.out / "index.json").write_text(json.dumps(index, separators=(",", ":"), ensure_ascii=False))
