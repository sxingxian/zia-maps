"""The lines, stations and exits of a country's trains, for finding a way with them on the phone:

    python bus/trains.py SG area.osm.pbf -o out --exits exits.geojson
    python bus/trains.py HK area.osm.pbf -o out

Lines, the order of their stops and their tracks come from OpenStreetMap, and so do the exits, but for Singapore: LTA's list
on data.gov.sg has them all, and tells whether a station is missing. How long a train takes is worked out from the length
of the track. When a line or many exits are missing, nothing is published and phones keep the file before.

trains.json: {"format": 1, "stations": [[name, lon, lat, [[exit, lon, lat], ...], [code, ...]], ...],
"lines": [{"id": "NEL", "no": "NE", "name", "colour", "stops": [station, ...], "secs": [from the first stop, ...], "road",
"every": [usual minutes between two trains in the peak, and at other times], "from": the first train, minutes of the day}]},
one line for each direction, places in hundred-thousandths of a degree.
"""
import argparse
import json
import pathlib
import re
from collections import defaultdict
from datetime import datetime, timezone

import osmium

from lines import HOLE, encode, metres, thin

# speed: km/h between stops; stop: seconds lost at each
MRT, LRT, FAST = {"speed": 62, "stop": 45}, {"speed": 35, "stop": 30}, {"speed": 80, "stop": 50}
TAIPEI, KL = {"speed": 50, "stop": 45}, {"speed": 55, "stop": 45}
SIX = 6 * 60
# By the map's name of a line: what stands on the signs, its name, how fast it is, and how often it comes. ends: other
# numbers for the trains to one of its ends. The minutes for Hong Kong: mtr.com.hk, "Train service frequency", 27 Dec 2026
COUNTRIES = {
    # on: open since 26 December 2026, while the map still ends the line before it; not used once the map has it
    "SG": {"box": (103.6, 1.15, 104.1, 1.5), "from": 330, "on": {"DTL": ("Expo", [("Xilin", (103.96505, 1.32906)), ("Sungei Bedok", (103.95715, 1.32035))])}, "lines": {
        "NSL": ("NS", "North South Line", MRT, [3, 6]), "EWL": ("EW", "East West Line", MRT, [3, 6]), "NEL": ("NE", "North East Line", MRT, [3, 6]),
        "CCL": ("CC", "Circle Line", MRT, [3, 6]), "DTL": ("DT", "Downtown Line", MRT, [3, 6]), "TEL": ("TE", "Thomson-East Coast Line", MRT, [3, 6]),
        "BPLRT": ("BP", "Bukit Panjang LRT", LRT, [3, 6]), "SKLRT": ("SK", "Sengkang LRT", LRT, [3, 6]), "PGLRT": ("PG", "Punggol LRT", LRT, [3, 6]),
    }},
    "HK": {"box": (113.85, 22.15, 114.35, 22.6), "from": SIX, "not": {"Racecourse"}, "one_way": {"705", "706"}, "ends": {"Lok Ma Chau": [10, 11], "LOHAS Park": [7, 12]}, "lines": {
        "TWL": ("TWL", "Tsuen Wan Line", MRT, [2, 4]), "KTL": ("KTL", "Kwun Tong Line", MRT, [2, 4]), "ISL": ("ISL", "Island Line", MRT, [2, 4]),
        "TKL": ("TKL", "Tseung Kwan O Line", MRT, [3, 5]), "SIL": ("SIL", "South Island Line", MRT, [3, 6]), "TML": ("TML", "Tuen Ma Line", MRT, [3, 7]),
        "EAL": ("EAL", "East Rail Line", MRT, [5, 7]), "TCL": ("TCL", "Tung Chung Line", FAST, [6, 9]), "AEL": ("AEL", "Airport Express", {"speed": 95, "stop": 60}, [10, 10]),
        "DRL": ("DRL", "Disneyland Resort Line", MRT, [5, 10]),
        **{no: (no, f"Light Rail {no}", LRT, every) for no, every in {"505": [8, 14], "507": [8, 15], "610": [10, 14], "614": [16, 18], "614P": [11, 14], "615": [16, 20],
                                                                    "615P": [11, 15], "705": [6, 9], "706": [6, 9], "751": [9, 12], "761P": [7, 12]}.items()},
    }},
    # around Taipei only: Kaohsiung's lines have the same letters. The minutes: metro.taipei, ntmetro.com.tw and Wikipedia; whole
    # trips were compared with the operators' (Bannan 50 min, Wenhu 48, Tamsui-Xinyi 55, Zhonghe-Xinlu 50 and 40)
    "TW": {"box": (121.1, 24.9, 121.7, 25.25), "from": SIX, "back": {"BL"}, "lines": {
        "BL": ("BL", "Bannan Line", TAIPEI, [5, 7]), "BR": ("BR", "Wenhu Line", TAIPEI, [3, 7]), "R": ("R", "Tamsui-Xinyi Line", TAIPEI, [5, 7]),
        "捷運紅線 (新北投支線)": ("R", "Xinbeitou Branch", TAIPEI, [8, 10]), "G": ("G", "Songshan-Xindian Line", TAIPEI, [5, 7]),
        "O": ("O", "Zhonghe-Xinlu Line", {"speed": 42, "stop": 45}, [6, 9]), "Y": ("Y", "Circular Line", TAIPEI, [6, 9]), "A": ("A", "Airport MRT", {"speed": 55, "stop": 50}, [15, 15]),
        "V": ("V", "Danhai Light Rail", LRT, [6, 10]), "K": ("K", "Ankeng Light Rail", LRT, [15, 15]), "LB": ("LB", "Sanying Line", {"speed": 42, "stop": 45}, [6, 8]),
    }},
    # myrapid.com.my and kliaekspres.com. Without KTM: its trains come once or twice an hour, so a usual wait would mislead
    "MY": {"box": (101.2, 2.6, 102.1, 3.5), "from": SIX, "lines": {
        "KJ": ("KJ", "Kelana Jaya Line", KL, [3, 7]), "AG": ("AG", "Ampang Line", KL, [6, 10]), "SP": ("SP", "Sri Petaling Line", KL, [6, 10]),
        "9": ("KG", "Kajang Line", KL, [5, 10]), "12": ("PY", "Putrajaya Line", KL, [5, 10]), "MR": ("MR", "KL Monorail", LRT, [7, 10]),
        "11": ("SA", "Shah Alam Line", KL, [8, 15]), "6": ("ERL", "KLIA Ekspres", {"speed": 120, "stop": 90}, [15, 20]), "7": ("ERL", "KLIA Transit", {"speed": 120, "stop": 90}, [15, 30]),
    }},
}
LINES = COUNTRIES["SG"]["lines"]
ONE = 250  # metres between the platforms of one station; further apart, as at Tampines, people change through the street
NEAR = 350  # metres to the station of an exit that is mapped with none
BESIDE = 150  # metres a stop may be from the track
NOT_YET = {"MARINA SOUTH"}  # LTA lists its exits, but no train stops there
CODES = {"OUTRAMPARK": ["EW16", "NE3", "TE17"], "HOUGANG": ["NE14"], "XILIN": ["DT36"]}  # the map has none for these

HAN = re.compile(r"[\u3000-\u9fff\uf900-\ufaff\uff00-\uffef]+")
said = lambda t: t.get("name:en") or HAN.sub(" ", t.get("name", "")).strip() or t.get("name", "")  # "沙田 Sha Tin"
# "Tampines (DT32)", "Sengkang - West Loop Clockwise", "Damansara Damai MRT Station", "Raja UdaRaja Uda"
plain = lambda name: re.sub(r"^(.{4,})\1$", r"\1", re.sub(r" (MRT|LRT) Station$", "", re.split(r" \(| - ", name)[0].strip()))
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


def read(pbf, lines=LINES, box=COUNTRIES["SG"]["box"]):
    """The routes [(id, line, colour, [(name, place)], track or None)], codes {name: [(place, codes)]}, and exits
    [(name of the station, exit, place)]."""
    routes, wanted, areas = [], set(), []
    for r in osmium.FileProcessor(pbf, osmium.osm.RELATION):
        t = r.tags
        if t.get("type") == "route" and t.get("ref") in lines and "construction" not in t and (t.get("route") in ("subway", "light_rail", "monorail") or t.get("network") == "ERL"):
            stops = [m.ref for m in r.members if m.type == "n" and m.role.startswith("stop")]
            ways = [m.ref for m in r.members if m.type == "w" and not m.role.startswith("platform")]
            routes.append((r.id, t["ref"], t.get("colour", "#748477"), stops, ways))
            wanted.update(ways)
        elif t.get("public_transport") == "stop_area":
            areas.append([m.ref for m in r.members if m.type == "n"])
    want = {n for r in routes for n in r[3]}
    stops, roads, codes, doors, english = {}, {}, defaultdict(list), {}, {}  # english: some platforms have no such name, though their station does
    for o in osmium.FileProcessor(pbf, osmium.osm.NODE | osmium.osm.WAY).with_locations():
        if o.is_node():
            at = (o.location.lon, o.location.lat)
            if o.tags.get("railway") in ("station", "stop") and o.tags.get("name") and o.tags.get("name:en"):
                english.setdefault(o.tags["name"], plain(o.tags["name:en"]))
            if o.id in want:
                stops[o.id] = (plain(said(o.tags)), at)
            if o.tags.get("railway") in ("subway_entrance", "train_station_entrance"):
                doors[o.id] = (re.sub(r"^(exit|entrance|出口)\s*", "", o.tags.get("ref", ""), flags=re.I).strip()[:4], at)
        elif o.id in wanted or o.tags.get("railway") == "station":
            nodes = [(n.location.lon, n.location.lat) for n in o.nodes if n.location.valid()]
            if o.id in wanted:
                roads[o.id] = nodes
            at = middle(nodes) if nodes else None
        if o.tags.get("railway") in ("station", "stop") and at and o.tags.get("name"):
            codes[key(plain(said(o.tags)))] += [(at, c) for c in re.findall(r"\b[A-Z]{1,2}\d{1,2}[A-Z]?\b", o.tags.get("ref", ""))]
    out = []
    for i, ref, colour, its, ways in routes:
        its = [(english.get(stops[s][0], stops[s][0]), stops[s][1]) for s in its if stops.get(s, [''])[0]]  # one without a name is a depot's
        if not its or not all(box[0] < x < box[2] and box[1] < y < box[3] for _, (x, y) in its[:1]):
            continue  # another city's, with the same number
        pieces = [roads[w] for w in ways if len(roads.get(w, ())) > 1]
        out.append((i, ref, colour, its, join(pieces) if pieces and len(pieces) == len(ways) else None))
    # an exit belongs to the station it is mapped with; the few that are with none, to the nearest one
    whose = {}
    for area in areas:
        name = next((stops[n][0] for n in area if n in stops), None)
        whose.update({n: name for n in area if n in doors and name})
    every = [s for _, _, _, its, _ in out for s in its]
    exits = []
    for n, (door, at) in doors.items():
        near = min(every, key=lambda s: metres(s[1], at), default=None)
        if near and (name := whose.get(n) or (metres(near[1], at) < NEAR and near[0])):
            exits.append((name, door, at))
    return out, codes, exits


def whole(routes):
    """Without the trains that go only a part of what others of their line do."""
    names = {r[0]: "|".join(["", *(key(n) for n, _ in r[3]), ""]) for r in routes}
    longest = sorted(routes, key=lambda r: (-len(r[3]), r[4] is None, r[0]))
    out = []
    for r in longest:
        if not any(o[1] == r[1] and names[r[0]] in names[o[0]] for o in out):
            out.append(r)
    return out


def further(i, ref, colour, stops, track, end, more):
    """A route that begins or ends at `end` goes on to the stations of `more`, straight from one to the next."""
    for back in (False, True):
        if stops and stops[0 if back else -1][0] == end:
            way = stops[::-1] if back else stops
            if track:
                nearer = metres(track[-1], way[-1][1]) < metres(track[0], way[-1][1])
                track = (track if nearer else track[::-1]) + [p for _, p in more]
            way = [*way, *more]
            return i, ref, colour, way[::-1] if back else way, track[::-1] if track and back else track
    return i, ref, colour, stops, track


def build(routes, codes, exits, country="SG"):
    """exits: [(name of the station, exit, place)]. Returns the file, and what is wrong."""
    here = COUNTRIES[country]
    known = here["lines"]
    routes = [r for r in routes if not any(n in here.get("not", ()) for n, _ in r[3])]
    for ref in here.get("back", ()):  # the map has all stops for one way only
        i, _, colour, stops, track = max((r for r in routes if r[1] == ref), key=lambda r: len(r[3]))
        routes = [r for r in routes if r[1] != ref] + [(i, ref, colour, stops, track), (-i, ref, colour, stops[::-1], track and track[::-1])]
    routes = [further(*r, *here.get("on", {}).get(r[1], ("", []))) for r in routes]
    wrong, groups = [], []  # groups: [name, [place of each platform]]
    def station(name, at):
        near = [g for g in groups if g[0] == name and metres(middle(g[1]), at) < ONE]
        if near:
            near[0][1].append(at)
            return groups.index(near[0])
        groups.append([name, [at]])
        return len(groups) - 1
    lines = []
    for i, ref, colour, stops, track in sorted(whole(routes), key=lambda r: (list(known).index(r[1]), r[0])):
        no, name, how, every = known[ref]
        if len(stops) < 2:
            print(f"  {ref} {i}: left out, the map knows only {len(stops)} of its stops")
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
        lines.append({"id": ref, "no": no, "name": name, "colour": {"orange": "#f8b61c"}.get(colour, colour), "stops": its, "secs": [round(s) for s in secs],
                      "every": next((e for end, e in here.get("ends", {}).items() if end in (stops[0][0], stops[-1][0])), every), "from": here["from"],
                      **({"road": encode(thin(track))} if track else {})})
        n = len(its) // 2 if loop else len(its) - 1
        print(f"  {no} {groups[its[0]][0]} > {groups[its[n]][0]}{' (loop)' if loop else ''}: {n + (not loop)} stops, {gone[n] / 1000:.1f} km, {secs[n] / 60:.0f} min")

    doors, left = defaultdict(list), set()
    by_name = defaultdict(list)
    for i, g in enumerate(groups):
        by_name[key(g[0])].append(i)
    for name, door, at in exits:
        short = key(re.sub(r" (MRT|LRT) STATION$", "", name))
        its = [i for i in by_name.get(short, ()) if country == "SG" or metres(middle(groups[i][1]), at) < 1000] or [i for i, g in enumerate(groups) if metres(middle(g[1]), at) < 500 and re.match(r"[A-Z]{2}\d", name)]
        if not its:
            left.add(name)
            continue
        doors[min(its, key=lambda i: metres(middle(groups[i][1]), at))].append([door, *place(at)])
    wrong += [f"{n} is on no line" for n in sorted(left) if country == "SG" and re.sub(r" (MRT|LRT) STATION$", "", n) not in NOT_YET]
    stations = []
    for i, (name, ps) in enumerate(groups):
        at = middle(ps)
        its = sorted({c for p, c in codes.get(key(name), []) if metres(p, at) < 500})
        its = its or (country == "SG" and CODES.get(key(name))) or []
        stations.append([name, *place(at), sorted(doors[i]), its])
        if not name or (not its and country != "HK"):  # Hong Kong's have none
            print(f"  {name or 'a stop without a name'} has no code")
        if not doors[i]:
            print(f"  {name} has no exits")
    light = {s for l in lines if known[l["id"]][2] is LRT for s in l["stops"]} if country == "HK" else set()  # stops in the street
    if (n := sum(not s[3] and i not in light for i, s in enumerate(stations))) > len(stations) / (20 if country == "SG" else 6):  # elsewhere the map lacks some, and people walk to the station itself
        wrong.append(f"{n} stations have no exits")
    for ref in known:
        if sum(l["id"] == ref for l in lines) < 2 - (ref in here.get("one_way", ())):
            wrong.append(f"{ref} does not go both ways")
    return {"format": 1, "stations": stations, "lines": lines}, wrong


def exits_of(geojson):
    return [(f["properties"]["STATION_NA"], re.sub(r"^Exit\s*", "", f["properties"]["EXIT_CODE"] or "", flags=re.I).strip()[:3], tuple(f["geometry"]["coordinates"][:2]))
            for f in geojson["features"]]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("country", choices=COUNTRIES)
    ap.add_argument("pbf")
    ap.add_argument("--exits", type=pathlib.Path)
    ap.add_argument("-o", "--out", type=pathlib.Path, required=True)
    a = ap.parse_args()
    routes, codes, exits = read(a.pbf, COUNTRIES[a.country]["lines"], COUNTRIES[a.country]["box"])
    found, wrong = build(routes, codes, exits_of(json.loads(a.exits.read_text())) if a.exits else exits, a.country)
    print(f"{len(found['stations'])} stations with {sum(len(s[3]) for s in found['stations'])} exits, {len(found['lines'])} lines, each way counted")
    if wrong:
        raise SystemExit("nothing is published:\n  " + "\n  ".join(wrong))
    text = json.dumps(found, separators=(",", ":"), ensure_ascii=False)
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "trains.json").write_text(text, encoding="utf-8")
    now = datetime.now(timezone.utc)
    (a.out / "index.json").write_text(json.dumps({"format": 1, "made": int(now.strftime("%Y%m%d")), "attribution": "© OpenStreetMap contributors" + (", LTA MRT Station Exit (data.gov.sg, Singapore Open Data Licence)" if a.exits else ""),
                                                  "areas": [{"name": "trains", "file": "trains.json", "bytes": len(text.encode())}]}, separators=(",", ":"), ensure_ascii=False))
