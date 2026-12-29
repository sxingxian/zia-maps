"""Puts public timetables (GTFS) on the metro and tram lines that rails.py made:

    python bus/rails_times.py FR --rails fr.json --zips folder -o fr-times.json     each timetable of rails_feeds.json is in folder as FR-0.zip, FR-1.zip ...

The file holds what a phone needs to say when the next trains come at any station, without asking anybody:

  from, days   the first day (YYYYMMDD) and how many there are; after the last one the times say nothing
  zones        time zones
  credits      [who published the times, a page with its terms, the first and the last of the days that it knows]
  services     on which of those days, as hexadecimal numbers: the lowest bit is the first day
  ways         one for each line and list of stops:
                 line, stops   the "line" and the stations of rails.py's file
                 to            where it goes, only when that is not its last stop
                 zone, by      positions in zones and credits
                 runs          minutes from the first stop to each
                 trips         [service, run, start, and so many minutes to the next, ...]; start: minutes after midnight, may pass 24:00
                 often         [service, run, from, to, minutes between two] where only that is published

A line has its times from one timetable. What does not lie on a line of the map is left out: a wrong time is worse than none.
"""
import argparse
import csv
import io
import json
import math
import pathlib
import re
import sys
import zipfile
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

from lines import metres
from timetable import fill, seconds, words

DAYS = 60
NEAR = 450  # metres from a stop of the timetable to the station in the map
MOST = 12 * 1024 ** 3  # of one table, unpacked: a broken or hostile zip must not run for ever
PART = .15  # of a line's trips that may be missing
RAIL = {0, 1, 2, 5, 7, 12, *range(100, 118), *range(400, 406), *range(900, 907), 1400}
WEEK = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
csv.field_size_limit(10 ** 8)


def table(z, name, *wanted):
    """The rows of a table as tuples of these columns; "" where one is missing."""
    path = next((n for n in z.namelist() if n.split("/")[-1] == name), None)
    if path is None:
        return
    if z.getinfo(path).file_size > MOST:
        raise ValueError(f"{name} is too big")
    with z.open(path) as f:
        rows = csv.reader(io.TextIOWrapper(f, "utf-8-sig", errors="replace", newline=""), skipinitialspace=True)
        head = [h.strip() for h in next(rows, [])]
        at = [head.index(w) if w in head else -1 for w in wanted]
        for row in rows:
            yield tuple(row[i].strip() if 0 <= i < len(row) else "" for i in at)


def services(z, today):
    """{service: the days it runs, a bit for each from today on}"""
    first, out = datetime.strptime(str(today), "%Y%m%d").date(), defaultdict(int)
    dates = [first + timedelta(i) for i in range(DAYS)]
    number = {int(d.strftime("%Y%m%d")): i for i, d in enumerate(dates)}
    for sid, a, b, *on in table(z, "calendar.txt", "service_id", "start_date", "end_date", *WEEK):
        if not a or not b:
            continue
        for i, d in enumerate(dates):
            if on[d.weekday()] == "1" and int(a) <= int(d.strftime("%Y%m%d")) <= int(b):
                out[sid] |= 1 << i
    for sid, day, what in table(z, "calendar_dates.txt", "service_id", "date", "exception_type"):
        if day and (i := number.get(int(day))) is not None:
            out[sid] = out[sid] | 1 << i if what == "1" else out[sid] & ~(1 << i)
    return {k: v for k, v in out.items() if v}


def alike(text):
    return {w for w in re.findall(r"\w+", text.lower()) if w not in ("line", "ligne", "linea", "línea", "linie", "metro", "tram", "the", "de", "la", "route", "tramway", "métro")}


class Map:
    """The lines of a country, to find the one that a list of places lies on."""

    def __init__(self, rails):
        self.stations, self.lines = rails["stations"], defaultdict(set)
        self.about, self.at, self.cells = {}, defaultdict(set), defaultdict(list)
        for way in rails["lines"]:
            self.lines[way["line"]].update(way["stops"])
            self.about.setdefault(way["line"], way)
        for line, its in self.lines.items():
            for i in its:
                self.at[i].add(line)
        for i, (_, x, y, *_) in enumerate(self.stations):
            self.cells[x // 1000, y // 500].append(i)

    def near(self, p):
        """[(metres, station)] around a place, the nearest first."""
        x, y = round(p[0] * 1e5), round(p[1] * 1e5)
        reach = 1 + int(NEAR / 1113 / max(.2, math.cos(math.radians(p[1]))))  # cells are 0.01 degrees wide
        found = ((metres((self.stations[i][1] / 1e5, self.stations[i][2] / 1e5), p), i) for a in range(-reach, reach + 1) for b in (-1, 0, 1) for i in self.cells.get((x // 1000 + a, y // 500 + b), ()))
        return sorted((d, i) for d, i in found if d < NEAR)

    def line(self, places, no, name, rail):
        """The line on which these places lie, and the station for each or None. `rail`: it may be a railway, which are not on the map."""
        around = [self.near(p) for p in places]
        count = Counter(line for its in around for line in {l for _, i in its for l in self.at[i]})
        best = None
        for line, n in count.items():
            part = n / len(places)
            a = self.about[line]
            exact = bool(no) and no.lower() == a["no"].lower()
            if n < 2 or part < .6 and not (exact and n > 2):  # a train may come from another line, and a tram goes round a building site
                continue
            said = exact or bool((alike(no) | alike(name)) & (alike(a["no"]) | alike(a["name"])))
            of = len({i for its in around for _, i in its if i in self.lines[line]}) / len(self.lines[line])
            if (rail and not (exact and part > .8)) or (not said and (part < .85 or of < .5)):
                continue
            score = part + of * .3 + said * .3 + exact * .5
            if best is None or score > best[0]:
                best = score, line
        if not best:
            return None
        its = self.lines[best[1]]
        return best[1], [next((i for _, i in s if i in its), None) for s in around]


def read(path, on, today, inside=None, metro=False):
    """The ways of one timetable: {(line, stops): {...}}, its time zone, what found no line, lines left out, and the first and last day it knows. `metro`: it calls its metro a railway."""
    z = zipfile.ZipFile(path)
    if inside:  # a zip of zips
        if z.getinfo(inside).file_size > MOST // 10:
            raise ValueError(f"{inside} is too big")
        z = zipfile.ZipFile(io.BytesIO(z.read(inside)))
    zone = next((a for a, in table(z, "agency.txt", "agency_timezone") if a), "")
    days = services(z, today)
    routes = {}
    for rid, no, name, kind in table(z, "routes.txt", "route_id", "route_short_name", "route_long_name", "route_type"):
        if kind.isdigit() and int(kind) in RAIL:
            routes[rid] = words(no, 24), words(name), not metro and (int(kind) == 2 or 100 <= int(kind) < 118)
    trips = {t: (r, s, words(h, 60)) for t, r, s, h in table(z, "trips.txt", "trip_id", "route_id", "service_id", "trip_headsign") if r in routes and s in days}
    calls = defaultdict(list)
    for t, stop, n, a, d in table(z, "stop_times.txt", "trip_id", "stop_id", "stop_sequence", "arrival_time", "departure_time"):
        if t in trips:
            calls[t].append((int(n), stop, seconds(d) if d else seconds(a)))
    used = {c[1] for its in calls.values() for c in its}
    places = {}
    for s, x, y, up in table(z, "stops.txt", "stop_id", "stop_lon", "stop_lat", "parent_station"):
        if s in used:
            try:
                places[s] = float(x), float(y)
            except ValueError:
                pass
    often = defaultdict(list)
    for t, a, b, step, exact in table(z, "frequencies.txt", "trip_id", "start_time", "end_time", "headway_secs", "exact_times"):
        if t in trips and (a := seconds(a)) is not None and (b := seconds(b)) is not None and (step or "0").isdigit() and int(step) >= 60:
            often[t].append((a, b, int(step), exact == "1"))

    found, lost, ways, kept = {}, Counter(), {}, Counter()
    for t, (r, s, head) in trips.items():
        seq = sorted(c for c in calls.pop(t, ()) if c[1] in places)
        times = fill([c[2] for c in seq])
        if len(seq) < 2 or not times:
            continue
        path = r, tuple(c[1] for c in seq)
        if path not in found:
            found[path] = on.line([places[c] for c in path[1]], *routes[r])
        if not found[path]:
            lost[r] += 1
            continue
        line, its = found[path]
        keep = [k for k, i in enumerate(its) if i is not None and (not k or i != next((j for j in its[k - 1::-1] if j is not None), None))]
        if len(keep) < 2:
            continue
        first = times[keep[0]]
        way = ways.setdefault((line, tuple(its[k] for k in keep)), {"to": Counter(), "trips": defaultdict(list), "often": set(), "routes": set()})
        kept[r] += 1
        way["routes"].add(r)
        way["to"][head if its[-1] is None or its[keep[0]] == its[keep[-1]] else ""] += 1
        run = tuple(round((times[k] - first) / 60) for k in keep)
        for a, b, step, exact in often.get(t, ()):
            a, b = a + first - times[0], b + first - times[0]
            if exact:
                way["trips"][days[s], run] += [x // 60 for x in range(a, b, step)]
            else:
                way["often"].add((days[s], run, a // 60, b // 60, round(step / 60)))
        if t not in often:
            way["trips"][days[s], run].append(first // 60)
    # where many trips of a line found no place, the others would say that the next one comes later than it does
    holes = {line for (line, _), w in ways.items() if (rs := w["routes"]) and any(lost[r] > PART * (lost[r] + kept[r]) for r in rs)}
    names = Counter()
    for r, n in lost.items():
        if not routes[r][2]:  # railways are not on the map
            names[" ".join(routes[r][:2]).strip()] += n
    known = 0
    for s in days.values():
        known |= s
    span = [(known & -known).bit_length() - 1, known.bit_length() - 1] if known else [0, -1]
    return {k: w for k, w in ways.items() if k[0] not in holes}, zone, names, holes, span


def build(rails, feeds, files, today=None):
    """`feeds`: [{"credit", "terms", "inside": the zip in the zip, "metro": true where its metro is called a railway}], the best one first; `files`: where each was saved."""
    today = today or int(date.today().strftime("%Y%m%d"))
    on, taken, out = Map(rails), {}, {"format": 1, "from": today, "days": DAYS, "zones": [], "credits": [], "services": [], "ways": []}

    def index(name, what):
        if what not in out[name]:
            out[name].append(what)
        return out[name].index(what)

    for n, (feed, path) in enumerate(zip(feeds, files)):
        try:
            ways, zone, lost, holes, span = read(path, on, today, feed.get("inside"), feed.get("metro", False))
        except (OSError, ValueError, KeyError, zipfile.BadZipFile) as e:  # one bad timetable must not stop the others
            print(f"  {feed['credit']}: {e!r}"[:300])
            continue
        mine = {line for line, _ in ways if taken.setdefault(line, n) == n}
        print(f"  {feed['credit']}: {len(mine)} lines, {sum(len(v) for w in ways.values() for v in w['trips'].values())} trips" + (f"; no line for {', '.join(f'{k} ({v})' for k, v in lost.most_common(12))}" if lost else ""))
        if holes:
            print(f"    left out, as too many of their trips are not on the map: {', '.join(on.about[i]['no'] or on.about[i]['name'] for i in sorted(holes))}")
        for (line, stops), w in sorted(ways.items()):
            if line not in mine:
                continue
            runs, trips, often = {}, [], []
            at = lambda run: runs.setdefault(run, len(runs))
            service = lambda mask: index("services", f"{mask:x}")
            for (mask, run), starts in sorted(w["trips"].items()):
                starts = sorted(set(starts))
                trips.append([service(mask), at(run), starts[0], *(b - a for a, b in zip(starts, starts[1:]))])
            for mask, run, a, b, step in sorted(w["often"]):
                often.append([service(mask), at(run), a, b, step])
            way = {"line": line, "stops": list(stops), "zone": index("zones", zone), "by": index("credits", [feed["credit"], feed["terms"], *span]), "runs": [list(r) for r in runs]}
            if to := w["to"].most_common(1)[0][0]:
                way["to"] = to
            out["ways"].append(way | ({"trips": trips} if trips else {}) | ({"often": often} if often else {}))
    return out


def tell(code, rails, made):
    lines = {w["line"]: w for w in rails["lines"]}
    has = {w["line"] for w in made["ways"]}
    all_, got = Counter(w["kind"] for w in lines.values()), Counter(lines[i]["kind"] for i in has)
    print(f"{code}: times for {len(has)} of {len(lines)} lines ({', '.join(f'{got[k]} of {n} {k}' for k, n in all_.items())})")
    without = [f"{w['no'] or w['name']} at {rails['stations'][w['stops'][0]][0]}" for i, w in lines.items() if i not in has]
    print(f"  without: {'; '.join(without[:60])}{' ...' if len(without) > 60 else ''}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("code")
    ap.add_argument("--rails", type=pathlib.Path, required=True)
    ap.add_argument("--zips", type=pathlib.Path, required=True)
    ap.add_argument("--today", type=int)
    ap.add_argument("-o", "--out", type=pathlib.Path, required=True)
    a = ap.parse_args()
    rails = json.loads(a.rails.read_text())
    feeds = json.loads((pathlib.Path(__file__).parent / "rails_feeds.json").read_text())[a.code]
    made = build(rails, feeds, [a.zips / f"{a.code}-{n}.zip" for n in range(len(feeds))], a.today)
    tell(a.code, rails, made)
    if made["ways"]:
        a.out.write_text(json.dumps(made, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
        print(f"  {a.out.stat().st_size / 1e3:.0f} kB")
