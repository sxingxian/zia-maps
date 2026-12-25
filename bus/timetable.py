"""Turns one GTFS timetable (a zip of tables) into one small JSON file for the Zia app.

The file holds everything a phone needs to show planned times without a connection:

  stops   [id, name, lon, lat, code] with positions in 1/100,000 degree; code: what the sign says, may be empty
  days    [weekdays, from, to, added, removed]: weekdays is a bit mask, Monday = 1; dates are YYYYMMDD numbers
  lines   one for each bus number, direction and list of stops:
            no, to, route    the number, where it goes, and the feed's route id
            stops            positions in `stops`, in driving order
            shape            the road, as an encoded polyline (5 decimals), where the feed has one
            runs             minutes from the first stop to each stop; trips with the same driving times share one
            trips            day, run, start for each trip, in one flat list; start is in minutes after midnight and
                             may pass 24:00
            ids              fnv1a(trip id) for each trip, to know the trip of a live bus; trips that go every so
                             many minutes share one
"""
import csv
import io
import json
import math
import re
import sys
import zipfile
from collections import Counter, defaultdict
from datetime import date

MAX_TABLE = 600 * 1024 * 1024  # unpacked: a broken or hostile zip must not fill the machine
SHAPE_ERROR = 8  # metres a simplified road may be off


def table(z, name):
    try:
        info = z.getinfo(name)
    except KeyError:
        return
    if info.file_size > MAX_TABLE:
        raise ValueError(f"{name} is too big")
    with z.open(info) as f:
        for row in csv.DictReader(io.TextIOWrapper(f, "utf-8-sig", errors="replace", newline="")):
            yield {(k or "").strip(): (v or "").strip() for k, v in row.items() if isinstance(v, str)}


def words(s, most=80):
    return re.sub(r"[\s\x00-\x1f\x7f]+", " ", s).strip()[:most]


SMALL = {"bas", "hub", "dan", "di", "ke", "hab", "kg", "jln", "tmn", "tkt", "sek", "opp", "the", "of", "sri", "lot", "pos", "ong", "tun", "tan", "ibu", "new"}


def calm(s):
    """HAB PANTAI HILLPARK -> Hab Pantai Hillpark. Short words may be initials (LRT, KL) and stay."""
    if s != s.upper():
        return s
    return re.sub(r"[A-Z]+", lambda m: m[0].capitalize() if (len(m[0]) > 3 and re.search("[AEIOU]", m[0])) or m[0].lower() in SMALL else m[0], s)


def sign(name, code):
    """Some services write the code of the stop in front of its name: KL2145 HOTEL SCOTT"""
    m = re.fullmatch(r"([A-Z]{1,3}\d{1,4}) +(.*\w.*)", name)
    return (calm(m[2]), m[1]) if m else (calm(name), code)


def seconds(s):
    m = re.fullmatch(r"\s*(\d{1,3}):(\d\d):(\d\d)\s*", s or "")
    return int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]) if m else None


def fnv1a(s):
    h = 0x811C9DC5
    for b in s.encode():
        h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return h or 1


def fill(times):
    """Stops without a time get one between their neighbours. None if the first or last has none."""
    if not times or times[0] is None or times[-1] is None:
        return None
    out, last = list(times), 0
    for i, t in enumerate(times):
        if t is None:
            continue
        if t < out[last]:
            return None  # going back in time: no use
        for k in range(last + 1, i):
            out[k] = out[last] + (t - out[last]) * (k - last) // (i - last)
        last = i
    return out


def simplify(points, error=SHAPE_ERROR):
    """Douglas-Peucker without recursion, in metres."""
    if len(points) < 3:
        return points
    k = 111_320 * math.cos(math.radians(points[0][1]))
    xy = [(x * k, y * 110_574) for x, y in points]
    keep = {0, len(points) - 1}
    todo = [(0, len(points) - 1)]
    while todo:
        a, b = todo.pop()
        (ax, ay), (bx, by) = xy[a], xy[b]
        dx, dy = bx - ax, by - ay
        n = dx * dx + dy * dy
        worst, at = error, None
        for i in range(a + 1, b):
            px, py = xy[i][0] - ax, xy[i][1] - ay
            t = min(1, max(0, (px * dx + py * dy) / n)) if n else 0
            d = math.hypot(px - t * dx, py - t * dy)
            if d > worst:
                worst, at = d, i
        if at:
            keep.add(at)
            todo += [(a, at), (at, b)]
    return [points[i] for i in sorted(keep)]


def polyline(points):
    out, px, py = [], 0, 0
    for x, y in points:
        ix, iy = round(x * 1e5), round(y * 1e5)
        for v in (iy - py, ix - px):
            v = ~(v << 1) if v < 0 else v << 1
            while v >= 0x20:
                out.append(chr((0x20 | (v & 0x1F)) + 63))
                v >>= 5
            out.append(chr(v + 63))
        px, py = ix, iy
    return "".join(out)


def is_bus(kind):
    return kind == "3" or (kind.isdigit() and 700 <= int(kind) < 800)


def build(data, box=(-180, -85, 180, 85), today=None):
    """`data`: the zip. `box`: west, south, east, north; stops outside are mistakes. Timetables that are over
    on `today` (YYYYMMDD) are left out."""
    today = today or int(date.today().strftime("%Y%m%d"))
    z = zipfile.ZipFile(io.BytesIO(data))
    zone = next((a.get("agency_timezone", "") for a in table(z, "agency.txt")), "")

    days = {}
    for c in table(z, "calendar.txt"):
        mask = sum(1 << i for i, d in enumerate(("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")) if c.get(d) == "1")
        days[c["service_id"]] = [mask, int(c["start_date"]), int(c["end_date"]), [], []]
    for c in table(z, "calendar_dates.txt"):
        d = days.setdefault(c["service_id"], [0, 0, 0, [], []])
        d[3 if c["exception_type"] == "1" else 4].append(int(c["date"]))
    until = max((max([d[2] if d[0] else 0, *d[3]]) for d in days.values()), default=0)
    live = {k for k, d in days.items() if (d[0] and d[2] >= today) or any(x >= today for x in d[3])}

    stops = {}
    for s in table(z, "stops.txt"):
        try:
            lon, lat = float(s["stop_lon"]), float(s["stop_lat"])
        except (KeyError, ValueError):
            continue
        if box[0] <= lon <= box[2] and box[1] <= lat <= box[3]:
            name, code = sign(words(s.get("stop_name", "")) or words(s["stop_id"], 40), words(s.get("stop_code", ""), 12))
            stops[s["stop_id"]] = [words(s["stop_id"], 40), name, round(lon * 1e5), round(lat * 1e5), code]

    routes = {r["route_id"]: r for r in table(z, "routes.txt") if is_bus(r.get("route_type", "3"))}
    trips = {t["trip_id"]: t for t in table(z, "trips.txt") if t["route_id"] in routes and t["service_id"] in live}

    calls = defaultdict(list)
    for c in table(z, "stop_times.txt"):
        if c["trip_id"] in trips and c["stop_id"] in stops:
            calls[c["trip_id"]].append((int(c["stop_sequence"]), c["stop_id"], seconds(c.get("departure_time")) if c.get("departure_time") else seconds(c.get("arrival_time"))))

    often = defaultdict(list)
    for f in table(z, "frequencies.txt"):
        a, b, step = seconds(f.get("start_time")), seconds(f.get("end_time")), int(f.get("headway_secs") or 0)
        if a is not None and b is not None and step >= 60:
            often[f["trip_id"]].append((a, b, step))

    lines, lost = {}, 0
    for tid, t in trips.items():
        seq = sorted(calls.pop(tid, []))
        times = fill([c[2] for c in seq])
        if len(seq) < 2 or not times:
            lost += 1
            continue
        path = tuple(c[1] for c in seq)
        r = routes[t["route_id"]]
        line = lines.setdefault((t["route_id"], t.get("direction_id", ""), path), {"r": r, "to": Counter(), "shape": Counter(), "trips": []})
        line["to"][words(t.get("trip_headsign", ""))] += 1
        line["shape"][t.get("shape_id", "")] += 1
        run = tuple(round((x - times[0]) / 60) for x in times)
        if tid in often:
            line["trips"] += [(t["service_id"], run, s // 60, fnv1a(tid)) for a, b, step in often[tid] for s in range(a, b, step)]
        else:
            line["trips"].append((t["service_id"], run, times[0] // 60, fnv1a(tid)))

    wanted = {l["shape"].most_common(1)[0][0] for l in lines.values()} - {""}
    roads = defaultdict(list)
    for p in table(z, "shapes.txt"):
        if p["shape_id"] in wanted:
            roads[p["shape_id"]].append((int(p["shape_pt_sequence"]), float(p["shape_pt_lon"]), float(p["shape_pt_lat"])))
    roads = {k: polyline(simplify([(x, y) for _, x, y in sorted(v)])) for k, v in roads.items()}

    used = sorted({s for _, _, path in lines for s in path})
    at = {s: i for i, s in enumerate(used)}
    services = sorted({t[0] for l in lines.values() for t in l["trips"]})
    day = {s: i for i, s in enumerate(services)}
    out = []
    for (rid, _, path), l in sorted(lines.items()):
        runs, flat, ids = {}, [], []
        for service, run, start, tid in sorted(l["trips"], key=lambda t: (t[2], day[t[0]], t[1])):
            flat += [day[service], runs.setdefault(run, len(runs)), start]
            ids.append(tid)
        line = {
            "no": words(l["r"].get("route_short_name", ""), 12) or words(l["r"].get("route_long_name", ""), 12) or words(rid, 12),
            "to": calm(l["to"].most_common(1)[0][0]) or stops[path[-1]][1],
            "route": words(rid, 40), "stops": [at[s] for s in path], "runs": [list(r) for r in runs], "trips": flat, "ids": ids,
        }
        road = roads.get(l["shape"].most_common(1)[0][0])
        if road:
            line["shape"] = road
        out.append(line)
    xs, ys = [stops[s][2] for s in used], [stops[s][3] for s in used]
    return {
        "format": 1, "zone": zone, "until": until,
        "box": [min(xs) / 1e5, min(ys) / 1e5, max(xs) / 1e5, max(ys) / 1e5] if used else None,
        "stops": [stops[s] for s in used], "days": [days[s] for s in services], "lines": out,
    }, {"stops": len(used), "lines": len(out), "trips": sum(len(l["ids"]) for l in out), "trips_without_times": lost, "until": until}


if __name__ == "__main__":
    made, facts = build(open(sys.argv[1], "rb").read())
    text = json.dumps(made, ensure_ascii=False, separators=(",", ":"))
    open(sys.argv[2], "w").write(text)
    print(facts, len(text), "bytes")
