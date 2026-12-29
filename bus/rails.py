"""The metro, light rail, monorail and tram lines of every country that has some, for the map and the pages of the app:

    python bus/rails.py --jobs                                        what to download, and for which countries
    osmium tags-filter extract.osm.pbf $(python bus/rails.py --tags AE QA SA) -o few.osm.pbf
    python bus/rails.py few.osm.pbf AE QA SA -o out [--known trains.json]
    python bus/rails.py --index out                                   index.json for the release

Everything comes from OpenStreetMap. Each country is a file such as fr.json, like trains.json (see trains.py), with "kind" for
each line: metro, light, mono or tram. An exit is [its letter, lon, lat, what is there]; a sixth thing at a station, 1 or -1, says that
its ticket hall lies on a level of its own above or below the street. "deep" is how high the track lies at each stop, 0 is the
ground: only the order counts. "plats" are the numbers of the platforms. Each of them is left out where the map does not say it. "every" is there only where the map says it. The track of
a line that goes back the way it came is not written twice: "as" is the number of the line that has it. "pieces" are tracks
in the map with holes between them. trains.py stays what directions use; --known puts its lines here in place of the map's.
"""
import argparse
import json
import math
import pathlib
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone

import osmium

from lines import encode, metres, thin
from trains import COUNTRIES, HAN, LRT, ONE, fit, join, middle, place, plain

WHERE = ("DZ AR AM AU AT AZ BD BY BE BO BA BR BG CA CL CN CO HR CZ DK DO EC EG EE ET FI FR GE DE GR HK HU IN ID IR IE IL IT JP KZ KP KR LV LU MO MY MU MX MA NL "
         "NG NO PK PA PE PH PL PT QA RO RU SA RS SG SK ES SE CH TW TH TN TR UA AE GB US UZ VE VN").split()
US = {"code": "US", "geofabrik": "north-america/us", "bbox": [-179.2, 17.8, -65.2, 71.5]}  # one file: PATH and Washington's metro cross states
# OpenStreetMap France's mirror has no file for these groups of Geofabrik's, only one for each country
MIRROR = {"QA": "asia/qatar", "SA": "asia/saudi_arabia", "AE": "asia/united_arab_emirates", "HK": "asia/china/hong_kong", "MO": "asia/china/macau", "IE": "europe/ireland"}
# km/h between stops, and seconds lost at each
KINDS = {"subway": ("metro", 52, 45), "light_rail": ("light", 42, 35), "monorail": ("mono", 42, 35), "tram": ("tram", 26, 25)}
COLOUR = {"metro": "#2f6fb0", "light": "#3f8f7f", "mono": "#7a6bb0", "tram": "#748477"}  # where the map has none
CSS = {"red": "#e1251b", "blue": "#0057b8", "green": "#00893e", "yellow": "#f5c400", "orange": "#f08a00", "purple": "#80379b", "brown": "#7b4b2a", "black": "#222222", "pink": "#e87bb0",
       "grey": "#7c8084", "gray": "#7c8084", "silver": "#9ea2a2", "gold": "#c99700", "violet": "#80379b", "white": "#e8e8e8", "magenta": "#d0197f", "cyan": "#00a3d9", "lime": "#8cc63f",
       "maroon": "#7d1f2f", "navy": "#1b2f6b", "teal": "#008080", "turquoise": "#1fb5ad", "olive": "#7d7d1b", "aqua": "#00a3d9", "lightblue": "#5bb8e8", "darkblue": "#12357e",
       "lightgreen": "#7cc576", "darkgreen": "#00603a", "darkred": "#96121a"}
MOST = 16  # ways one line may go, with all its branches
HERE = .6  # of the stops of a line that must be in this extract: else it is the neighbour's
LATIN = re.compile(r"^[^\u0370-\u1dff\u2e80-\uffef]*$")  # signs that people read by our letters
STOPS = ("station", "stop", "tram_stop", "halt")
DOORS = ("subway_entrance", "train_station_entrance")
GATES = {"barrier": ("turnstile", "full-height_turnstile", "ticket_gate"), "vending": ("public_transport_tickets",)}  # these stand in the hall
NUMBER = re.compile(r"[A-Z]?\d{1,2}[A-Za-z]?|[A-Z]")


def countries():
    of = {c["code"]: c for c in json.loads((pathlib.Path(__file__).parent.parent / "countries.json").read_text())["countries"]}
    return {code: US if code == "US" else of[code] for code in WHERE}


def jobs():
    """[{"from": extract, "codes": "AE QA SA", "name"}]"""
    by = defaultdict(list)
    for code, c in countries().items():
        by[c["geofabrik"]].append(code)
    return [{"from": g, "codes": " ".join(codes), "name": "-".join(codes)} for g, codes in by.items()]


def mirrors(codes):
    """The same from OpenStreetMap France, which spells some paths differently (see pipeline/country.py)."""
    def spelt(path):
        region, slash, name = path.replace("australia-oceania/", "oceania/").rpartition("/")
        return region + slash + name.replace("-", "_")
    of = countries()
    return list(dict.fromkeys(MIRROR.get(c) or of[c].get("mirror") or spelt(of[c]["geofabrik"]) for c in codes))


def tags(codes):
    kinds = ",".join(KINDS)
    return [f"r/route={kinds}", f"r/route_master={kinds}", *(f"r/ISO3166-1{a}={c}" for c in codes for a in ("", ":alpha2")), f"n/railway={','.join(STOPS + DOORS)}", *(f"n/{k}={','.join(v)}" for k, v in GATES.items())]


def said(t):
    """A name as people from elsewhere can read it: what stands on the signs if that is in our letters."""
    name = t.get("name", "")
    if name and LATIN.match(name):
        return name
    other = t.get("name:en") or t.get("int_name") or t.get("name:latin") or next((v for k, v in ((x.k, x.v) for x in t) if k.startswith("name:") and k.endswith("Latn")), None)
    return other or (HAN.sub(" ", name).strip() if re.search(r"[A-Za-z]{3}", name) else name)


def colour(text, kind):
    text = (text or "").strip().lower().replace(" ", "")
    if re.fullmatch(r"#[0-9a-f]{3}", text):
        text = "#" + "".join(c * 2 for c in text[1:])
    return text if re.fullmatch(r"#[0-9a-f]{6}", text) else CSS.get(text, COLOUR[kind])


def minutes(text):
    """"00:05", "5", "00:05:00" or "3-6" as [in the peak, at other times]; None when it is something else."""
    def one(s):
        if m := re.fullmatch(r"(\d{1,2}):(\d\d)(:\d\d)?", s):
            return int(m[1]) * 60 + int(m[2])
        return int(s) if re.fullmatch(r"\d{1,3}", s) else None
    all_ = [one(s.strip()) for s in (text or "").split("-")]
    return [min(all_), max(all_)] if 0 < len(all_) < 3 and all(n and 0 < n <= 120 for n in all_) else None


def whole(text):
    """The first number in "-2", "-2;-1" or "-1.5"."""
    m = re.match(r"\s*(-?\d+)", text or "")
    return int(m[1]) if m else None


def height(t):
    """How high a track lies: the layer it is drawn in, which nearly every tunnel and bridge has."""
    return whole(t["layer"]) or 0 if "layer" in t else -1 if t.get("tunnel", "no") != "no" else 1 if t.get("bridge", "no") != "no" else 0


def read(pbf):
    """The routes [{id, kind, ref, name, colour, net, every, took, stops: [(name, place)], part, ways: [[place]]}] with what their
    master says, the codes of stations {name: [(place, code)]}, their exits [(letter, place, name)] and their gates [(place, level)]."""
    routes, masters, wanted, want = [], {}, set(), set()
    for r in osmium.FileProcessor(pbf, osmium.osm.RELATION):
        t = r.tags
        if any(k in t for k in ("construction", "proposed", "disused", "abandoned", "razed")) or t.get("state") in ("proposed", "construction", "disused", "abandoned") or t.get("operational_status") == "closed":
            continue
        if t.get("type") == "route_master" and t.get("route_master") in KINDS:
            its = {"id": r.id, "ref": t.get("ref", ""), "name": said(t), "colour": t.get("colour", ""), "every": t.get("interval", "")}
            masters.update({m.ref: its for m in r.members if m.type == "r"})
        elif t.get("type") == "route" and t.get("route") in KINDS:
            stops = [(m.type, m.ref) for m in r.members if "stop" in m.role and m.type == "n"]
            other = [(m.type, m.ref) for m in r.members if m.role.startswith("platform") and m.type in "nw"]
            loose = [(m.type, m.ref) for m in r.members if m.type == "n" and "stop" not in m.role and not m.role.startswith("platform")]
            ways = [m.ref for m in r.members if m.type == "w" and not m.role.startswith("platform")]
            routes.append({"id": r.id, "kind": t["route"], "ref": t.get("ref", ""), "name": said(t), "colour": t.get("colour", ""), "net": t.get("network") or t.get("operator") or "",
                           "every": t.get("interval", ""), "took": t.get("duration", ""), "try": [stops, loose, other], "ways": ways})
            wanted.update(ways)
            wanted.update(i for k, i in other if k == "w")
            want.update(i for k, i in stops + other + loose if k == "n")
    points, roads, codes, high, signs, doors, gates = {}, {}, defaultdict(list), {}, {}, [], []
    for o in osmium.FileProcessor(pbf, osmium.osm.NODE | osmium.osm.WAY).with_locations():
        if o.is_node():
            at = (o.location.lon, o.location.lat)
            name = plain(said(o.tags))
            if o.id in want:
                points[("n", o.id)] = (name, at, o.tags.get("railway") in STOPS or "public_transport" in o.tags)
            if o.tags.get("railway") in DOORS:
                doors.append((re.sub(r"^(exit|entrance|出口|出入口)\s*", "", o.tags.get("ref", ""), flags=re.I).strip()[:4], at, name))
            elif any(o.tags.get(k) in v for k, v in GATES.items()) and (level := whole(o.tags.get("level"))) is not None:
                gates.append((at, level))
            if ("n", o.id) in points and NUMBER.fullmatch(ref := o.tags.get("ref") or o.tags.get("local_ref") or ""):
                signs[("n", o.id)] = ref
            if name and o.tags.get("railway") in STOPS and (m := re.fullmatch(r"[A-Z]{1,3}-?\d{1,3}[A-Z]?(\s*[;/]\s*[A-Z]{1,3}-?\d{1,3}[A-Z]?)*", o.tags.get("ref", ""))):
                codes[name] += [(at, c) for c in re.split(r"\s*[;/]\s*", m[0])]
        elif o.id in wanted:
            roads[o.id] = [(n.location.lon, n.location.lat) for n in o.nodes if n.location.valid()]
            high[o.id] = height(o.tags)
            if NUMBER.fullmatch(ref := o.tags.get("ref") or o.tags.get("local_ref") or ""):
                signs[("w", o.id)] = ref
            if roads[o.id]:
                points[("w", o.id)] = (plain(said(o.tags)), middle(roads[o.id]), True)
    out = []
    for r in routes:
        best = [], 0
        plats = [(points[m][1], signs[m]) for m in r["try"][2] if m in points and m in signs]
        for i, members in enumerate(r.pop("try")):  # stops; else nodes that say themselves that they are one; else platforms
            its = [points[m] for m in members if m in points and points[m][0] and (i != 1 or points[m][2])]
            its = [(n, p) for k, (n, p, _) in enumerate(its) if not k or its[k - 1][0] != n]
            if len(its) > max(1, len(best[0])):
                best = its, sum(m in points for m in members) / len(members)
                break
        master = masters.get(r["id"], {})
        out.append({**r, "stops": best[0], "part": best[1], "whole": all(w in roads for w in r["ways"]), "ways": [roads[w] for w in r["ways"] if len(roads.get(w, ())) > 1], "master": master,
                    "levels": [(roads[w], high[w]) for w in r["ways"] if len(roads.get(w, ())) > 1], "plats": plats})
    return out, codes, doors, gates


def beside(way, at):
    """Metres from a place to a track."""
    k = math.cos(math.radians(at[1]))
    flat = [((x - at[0]) * k * 111320, (y - at[1]) * 111320) for x, y in way]
    best = 1e9
    for (ax, ay), (bx, by) in zip(flat, flat[1:]):
        dx, dy = bx - ax, by - ay
        t = max(0, min(1, -(ax * dx + ay * dy) / (dx * dx + dy * dy or 1)))
        best = min(best, math.hypot(ax + t * dx, ay + t * dy))
    return best


def levels(route, stops):
    """What the map says at each of these places: how high the track lies, and the platform. Empty where it says nothing."""
    deep = [min(((beside(w, p), h) for w, h in route["levels"]), default=(1e9, 0)) for p in stops]
    plats = [min(((metres(q, p), n) for q, n in route["plats"]), default=(1e9, "")) for p in stops]
    out = {"deep": [h if d < 150 else 0 for d, h in deep], "plats": [n if d < 250 else "" for d, n in plats]}
    return {k: v for k, v in out.items() if any(v)}


def like(stops, routes):
    """The route of the map that stops at the same places in the same order."""
    def same(r):
        k = 0
        for p in stops:
            k = next((i + 1 for i in range(k, len(r["stops"])) if metres(r["stops"][i][1], p) < 300), k)
            yield k and metres(r["stops"][k - 1][1], p) < 300
    best = max(routes, key=lambda r: (sum(map(bool, same(r))), -len(r["stops"])), default=None)
    return best if best and sum(map(bool, same(best))) > .8 * len(stops) else None


def lines_of(routes):
    """The routes sorted into lines: those of one master, or with the same number, network and kind close to each other."""
    groups, of = defaultdict(list), {}
    for r in routes:
        # the name without where it goes: "Tram 5: A => B"
        name = r["ref"] or re.split(r"\s*(?::|=>|→|->|⇒)", r["name"])[0]
        key = (r["kind"], name, r["net"])
        groups[of.setdefault(r["master"]["id"], key) if r["master"] else key].append(r)
    out = []
    for its in groups.values():
        near = []  # the same number in two cities
        for r in its:
            at = [g for g in near if any(metres(a, b) < 3000 for o in g for _, a in o["stops"] for _, b in r["stops"][:1] + r["stops"][-1:])]
            for g in at:
                near.remove(g)
            near.append([r, *(o for g in at for o in g)])
        out += near
    return out


def ways_of(line):
    """Enough of a line's routes to go from every stop to every other that one of them reaches: the longest first."""
    seen, out = set(), []
    for r in sorted(line, key=lambda r: (-len(r["stops"]), not r["whole"], r["id"])):
        names = [n for n, _ in r["stops"]]
        pairs = set(zip(names, names[1:]))
        if len(names) > 1 and (new := pairs - seen) and (not out or len(new) > .1 * len(pairs)) and len(out) < MOST:
            out.append(r)
            seen |= pairs
    return out


def sewn(ways):
    """Tracks in any order, joined where the end of one is the beginning of another."""
    ends, left = defaultdict(set), dict(enumerate(ways))
    for i, w in left.items():
        ends[w[0]].add(i), ends[w[-1]].add(i)
    out = []
    while left:
        i, w = left.popitem()
        w = list(w)
        for _ in range(2):
            while (n := next((k for k in ends[w[-1]] if k in left), None)) is not None:
                o = left.pop(n)
                w += o[1:] if o[0] == w[-1] else o[-2::-1]
            w.reverse()
        out.append(w)
    return out


def build(routes, codes, inside=lambda p: True, known=None, doors=(), gates=()):
    stations, by_name, lines = [], defaultdict(list), []  # stations: [name, [places]]

    def station(name, at):
        for i in by_name[name]:
            if metres(middle(stations[i][1]), at) < ONE:
                stations[i][1].append(at)
                return i
        stations.append([name, [at]])
        by_name[name].append(len(stations) - 1)
        return len(stations) - 1

    mine = [r for r in routes if len(r["stops"]) > 1 and r["part"] >= HERE and inside(r["stops"][len(r["stops"]) // 2][1])]
    for line in lines_of(mine):
        kept = ways_of(line)
        first = len(lines)
        for r in kept:
            m, (kind, speed, stop) = r["master"], KINDS[r["kind"]]
            its, points = [station(*s) for s in r["stops"]], [p for _, p in r["stops"]]
            loop = its[0] == its[-1] and len(its) > 3 and len(set(its)) == len(its) - 1
            tracks = [t for o in [r, *(o for o in line if o is not r)][:4] if o["whole"] and o["ways"] and (t := join(o["ways"]))]
            found = next((f for t in tracks for way in (t, t[::-1]) if (f := fit(way, points[:-1] * 2 if loop else points, loop))), None)
            if loop:
                its, points = its[:-1] * 2, points[:-1] * 2
            gone = found[1] if found else [0]
            for a, b in zip(points, points[1:]) if not found else ():
                gone.append(gone[-1] + metres(a, b) * 1.15)
            secs = [0]
            for a, b in zip(gone, gone[1:]):
                secs.append(secs[-1] + stop + (b - a) / 1000 / speed * 3600)
            took = minutes(r["took"])  # what the map says it takes, when that can be
            n = len(its) // 2 if loop else len(its) - 1
            if took and .5 < (k := took[0] * 60 / secs[n]) < 2:
                secs = [s * k for s in secs]
            no = (m.get("ref") or r["ref"]).strip()
            name = re.split(r"\s*(?::\s|=>|→|->|⇒)", m.get("name") or r["name"])[0].strip() or no
            one = {"id": f"{r['id']}", "no": no if len(no) <= 8 else "", "name": name, "kind": kind, "colour": colour(m.get("colour") or r["colour"], kind), "stops": its, "secs": [round(s) for s in secs]}
            one |= levels(r, points)
            if every := minutes(r["every"]) or minutes(m.get("every")):
                one["every"] = every
            back = next((i for i in range(first, len(lines)) if "as" not in lines[i] and lines[i]["stops"] == its[::-1]), None)
            if back is not None:
                one["as"] = back
            elif found:
                one["road"] = encode(thin(found[0][:len(found[0]) // 2 + 1] if loop else found[0]))
            elif r["ways"]:
                one["pieces"] = [encode(thin(w)) for w in sewn(r["ways"])]
            one["line"] = first  # which of these are one line, by the first of them
            lines.append(one)

    out = []
    for name, places in stations:
        at = middle(places)
        out.append([name, *place(at), [], sorted({c for p, c in codes.get(name, ()) if metres(p, at) < 500})])
    if known:  # trains.py's: with the usual minutes, and looked at one by one
        cc, had = known
        ways, start = COUNTRIES[cc]["lines"], len(out)
        out += [[*s[:3], [[*d[:3], ""] for d in s[3]], s[4]] for s in had["stations"]]
        firsts = {}
        for l in had["lines"]:
            firsts.setdefault(l["id"], len(lines))
            lines.append({**l, "kind": "light" if ways[l["id"]][2] is LRT else "metro", "stops": [s + start for s in l["stops"]], "line": firsts[l["id"]]})
            points = [(s[1] / 1e5, s[2] / 1e5) for s in (had["stations"][i] for i in l["stops"])]
            half = len(points) // 2 if l["stops"][0] == l["stops"][len(points) // 2] else len(points)  # a loop is there twice
            if r := like(points[:half], routes):
                lines[-1] |= {k: (v * 2)[:len(points)] if half < len(points) else v for k, v in levels(r, points[:half]).items()}
    halls(out, doors, gates)
    return {"format": 1, "stations": out, "lines": lines}


def halls(stations, doors, gates):
    """Puts each exit, and the ticket hall, at the nearest station."""
    cells = defaultdict(list)
    for i, (_, x, y, *_) in enumerate(stations):
        cells[x // 500, y // 500].append(i)

    def nearest(at, most):
        x, y = place(at)
        near = [(metres((stations[i][1] / 1e5, stations[i][2] / 1e5), at), i) for a in (-1, 0, 1) for b in (-1, 0, 1) for i in cells.get((x // 500 + a, y // 500 + b), ())]
        return i if near and (d := min(near))[0] < most and ((i := d[1]) is not None) else None

    found, floors = defaultdict(dict), defaultdict(list)
    for ref, at, name in doors:
        if ref and (i := nearest(at, 400)) is not None:
            found[i].setdefault(ref, [ref, *place(at), "" if name == stations[i][0] else re.sub(rf"^{re.escape(stations[i][0])}.*", "", name)[:40]])
    for i, its in found.items():
        for d in stations[i][3]:  # those of trains.py, which the map may not have
            its.setdefault(d[0], d)
        stations[i][3] = [its[k] for k in sorted(its, key=lambda k: (re.sub(r"\d", "", k), int(re.sub(r"\D", "", k) or 0)))]
    for at, level in gates:
        if (i := nearest(at, 250)) is not None:
            floors[i].append(level)
    for i, its in floors.items():
        if level := Counter(its).most_common(1)[0][0]:
            stations[i].append(1 if level > 0 else -1)


def border(pbf, code):
    """Is a place inside the country? By its border in the map, or by its box when the border is not whole."""
    from shapely import wkb
    from shapely.geometry import Point, box
    from shapely.prepared import prep
    shape = None
    try:
        make = osmium.geom.WKBFactory()
        for o in osmium.FileProcessor(pbf).with_areas(osmium.filter.KeyFilter("ISO3166-1", "ISO3166-1:alpha2")):
            if o.is_area() and code in (o.tags.get("ISO3166-1"), o.tags.get("ISO3166-1:alpha2")):
                shape = wkb.loads(make.create_multipolygon(o), hex=True)
    except RuntimeError as e:
        print(f"  the border of {code}: {e}")
    if shape is None:
        w, s, e, n = countries()[code]["bbox"]
        print(f"  the border of {code} is not whole here: by its box")
        shape = box(w, s, e, n)
    ready = prep(shape)
    return lambda p: ready.contains(Point(p))


def tell(code, found):
    lines = found["lines"]
    own = {l["line"] for l in lines}
    kinds = Counter(lines[i]["kind"] for i in own)
    drawn = [l for l in lines if "as" not in l]
    ok, holes = sum("road" in l for l in drawn), sum("pieces" in l for l in drawn)
    print(f"{code}: {len(own)} lines ({', '.join(f'{n} {k}' for k, n in kinds.most_common())}), {len(found['stations'])} stations; "
          f"tracks: {ok} whole, {holes} in pieces, {len(drawn) - ok - holes} none; {sum('every' in l for l in lines)} of {len(lines)} ways say how often")
    there = [s for s in found["stations"] if s[3]]
    print(f"  {len(there)} stations with exits, {sum(any(d[3] for d in s[3]) for s in there)} of them say where these lead; {sum(len(s) > 5 for s in found['stations'])} with a hall on its own level; "
          f"{sum('deep' in l for l in lines)} ways with heights, {sum('plats' in l for l in lines)} with platforms")
    for i in sorted(own):  # each once, to look them over in the log
        ways = [l for l in lines if l["line"] == i]
        w = max(ways, key=lambda l: len(l["stops"]))
        name = lambda k: found["stations"][w["stops"][k]][0]
        print(f"  {w['kind']} {w['no'] or '-'} {w['name']}, {w['colour']}: {name(0)} to {name(-1)}, {len(w['stops'])} stops, {round(w['secs'][-1] / 60)} min, {len(ways)} ways")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("pbf", nargs="?")
    ap.add_argument("codes", nargs="*")
    ap.add_argument("--jobs", action="store_true")
    ap.add_argument("--mirrors", nargs="+")
    ap.add_argument("--tags", nargs="+")
    ap.add_argument("--index", type=pathlib.Path)
    ap.add_argument("--known", type=pathlib.Path, help="a folder with sg.json, hk.json ... as trains.py made them")
    ap.add_argument("-o", "--out", type=pathlib.Path)
    a = ap.parse_args()
    write = lambda path, what: path.write_text(json.dumps(what, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    if a.jobs:
        print(json.dumps(jobs()))
    elif a.mirrors:
        print(*mirrors(a.mirrors))
    elif a.tags:
        print(*tags(a.tags))
    elif a.index:
        files = sorted(p for p in a.index.glob("??.json"))
        areas = [{"name": p.stem, "file": p.name, "bytes": p.stat().st_size, "times": (p.parent / f"{p.stem}-times.json").exists(), "halls": (p.parent / f"{p.stem}-halls.json").exists()} for p in files]
        write(a.index / "index.json", {"format": 1, "made": int(datetime.now(timezone.utc).strftime("%Y%m%d")), "attribution": "© OpenStreetMap contributors", "areas": areas})
        print(f"{len(files)} countries, {sum(x['times'] for x in areas)} with timetables, {sum(x['bytes'] for x in areas) / 1e6:.1f} MB")
    else:
        routes, codes, doors, gates = read(a.pbf)
        a.out.mkdir(parents=True, exist_ok=True)
        for code in a.codes:
            file = a.known and a.known / f"{code.lower()}.json"
            known = (code, json.loads(file.read_text())) if file and file.exists() else None
            inside = border(a.pbf, code)
            if known:
                w, s, e, n = COUNTRIES[code]["box"]
                here = inside
                inside = lambda p: here(p) and not (w < p[0] < e and s < p[1] < n)
            found = build(routes, codes, inside, known, doors, gates)
            tell(code, found)
            if not found["lines"]:
                sys.exit(f"{code} has no lines: nothing is written")
            write(a.out / f"{code.lower()}.json", found)
