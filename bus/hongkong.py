"""The bus stops and lines of Hong Kong, ready to be a release:

    python3 bus/hongkong.py <folder with the release before, may be empty> <out>

Hong Kong publishes no timetable but tells when the next buses come, stop by stop. So this file holds only stops and
lines (the format of timetable.py, without trips), and the app asks for the times: "times" in index.json.

Three companies: KMB and Long Win (K), Citybus (C), New Lantao Bus (N). Each numbers stops its own way. A stop that
two of them share becomes one, with both ids: "K18492910339410B1+C001027".
"""
import json
import math
import os
import pathlib
import re
import sys
import time
import urllib.error
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from publish import due

KMB = "https://data.etabus.gov.hk/v1/transport/kmb"
CTB = "https://rt.data.gov.hk/v2/transport/citybus"
NLB = "https://rt.data.gov.hk/v2/transport/nlb"
BOX = [113.8, 22.1, 114.5, 22.6]
SAME = 25  # metres between the signs of two companies at one stop
SHARED = 120  # and on a line that both of them run, where the lists of stops tell more than the distance
AT_ONCE = 6
MOST = 32 * 1024 * 1024
AS_IS = {"MTR", "HK", "HKU", "HKUST", "CUHK", "YMCA", "YWCA", "HSBC", "HZMB", "II", "III", "IV", "TVB", "KMB", "BBI", "PTI", "ICC", "IFC"}


def get(url):
    for wait in (2, 10, 40, None):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"accept": "application/json", "user-agent": "bus-stops-builder/1.0"}), timeout=60) as r:
                body = r.read(MOST + 1)
            if len(body) > MOST:
                raise ValueError("answer too big")
            return json.loads(body)
        except (OSError, ValueError) as e:
            if wait is None or (isinstance(e, urllib.error.HTTPError) and e.code in (404, 422)):
                raise
            # a service that counts the questions says how long to wait
            told = e.headers.get("retry-after", "") if isinstance(e, urllib.error.HTTPError) else ""
            time.sleep(min(int(told), 120) + 1 if told.isdigit() else wait)


def nice(name):
    """KMB shouts: "SHAU KEI WAN BUS TERMINUS" -> "Shau Kei Wan Bus Terminus"."""
    word = lambda m: m[0] if m[0] in AS_IS else m[0][0] + m[0][1:].lower()
    part = lambda m: m[0] if m[0] != m[0].upper() or re.fullmatch(r"\(\w{1,4}", m[0]) else re.sub(r"[A-Z][A-Z'’]*", word, m[0])
    return re.sub(r"\(?[^()]+", part, " ".join(re.sub(r"(?<=\w)\(", " (", name).split()))  # what is in brackets on its own: "(GTC)" stays


def fetch(get=get):
    """-> stops {id: (name, lon, lat)}, lines [(no, key, [stop ids])]. The key is what the server calls a line."""
    stops, lines = {}, []
    # KMB: everything in two answers
    for s in get(f"{KMB}/stop")["data"]:
        stops["K" + s["stop"]] = (nice(s["name_en"]), float(s["long"]), float(s["lat"]))
    ways = defaultdict(list)
    for r in get(f"{KMB}/route-stop")["data"]:
        ways[r["route"], r["bound"], int(r["service_type"])].append((int(r["seq"]), "K" + r["stop"]))
    lines += [(no, f"K{no}:{way}:{kind}", [s for _, s in sorted(at)]) for (no, way, kind), at in sorted(ways.items())]

    with ThreadPoolExecutor(AT_ONCE) as many:
        # Citybus: line by line, then stop by stop
        asked = [(r["route"], way) for r in get(f"{CTB}/route/ctb")["data"] for way in ("outbound", "inbound")]
        for (no, way), a in zip(asked, many.map(lambda q: get(f"{CTB}/route-stop/CTB/{q[0]}/{q[1]}"), asked)):
            if a["data"]:
                lines.append((no, f"C{no}:{way[0].upper()}", ["C" + r["stop"] for r in sorted(a["data"], key=lambda r: int(r["seq"]))]))
        ids = sorted({s for _, key, at in lines if key[0] == "C" for s in at})
        for i, a in zip(ids, many.map(lambda i: get(f"{CTB}/stop/{i[1:]}"), ids)):
            s = a["data"]
            if s:
                stops[i] = (nice(s["name_en"].split(",")[0]), float(s["long"]), float(s["lat"]))
        # New Lantao Bus: its answers about a stop do not name the direction, only where the bus goes
        routes = get(f"{NLB}/route.php?action=list")["routes"]
        for r, a in zip(routes, many.map(lambda r: get(f"{NLB}/stop.php?action=list&routeId={r['routeId']}"), routes)):
            at = a.get("stops") or []
            for s in at:
                stops["N" + str(s["stopId"])] = (nice(s["stopName_e"]), float(s["longitude"]), float(s["latitude"]))
            lines.append((r["routeNo"], f"N{r['routeNo']}:{r['routeId']}", ["N" + str(s["stopId"]) for s in at]))
    return stops, lines


def metres(a, b):
    return math.hypot((a[1] - b[1]) * 111320 * math.cos(math.radians(a[2])), (a[2] - b[2]) * 111320)


def headings(stops, lines):
    """Which way buses go at each stop: two signs on opposite sides of a road are not one stop."""
    leaving, arriving = defaultdict(lambda: [0.0, 0.0]), defaultdict(lambda: [0.0, 0.0])
    for _, _, at in lines:
        for i, s in enumerate(at):
            a, b, sums = (s, at[i + 1], leaving) if i + 1 < len(at) else (at[i - 1], s, arriving)
            if far := metres(stops[a], stops[b]):
                sums[s][0] += (stops[b][1] - stops[a][1]) * 111320 * math.cos(math.radians(22.3)) / far
                sums[s][1] += (stops[b][2] - stops[a][2]) * 111320 / far
    # where a line ends tells little when others set off from there
    return {s: (x / n, y / n) for s, (x, y) in {**arriving, **leaving}.items() if (n := math.hypot(x, y)) > 0.01}


def shared(stops, lines):
    """The signs of Citybus and KMB along the lines they run together, such as 102 through the harbour tunnel."""
    kmb = defaultdict(list)
    for no, key, at in lines:
        if key[0] == "K":
            kmb[no].append(at)
    pairs = {}
    for no, key, at in lines:
        for other in kmb[no] if key[0] == "C" else ():
            near = [min((metres(stops[s], stops[t]), s, t) for t in other) for s in at]
            near = [p for p in near if p[0] <= SHARED]
            if len(near) >= 0.7 * min(len(at), len(other)):  # otherwise only the number is the same
                pairs.update({(s, t): far for far, s, t in near})
    return pairs


def together(stops, lines):
    """Which stop each sign belongs to: {id: id of the stop it joins}."""
    way = headings(stops, lines)
    grid = defaultdict(list)
    cell = lambda s: (int(stops[s][1] * 2000), int(stops[s][2] * 2000))  # some 50 m
    for s in stops:
        grid[cell(s)].append(s)
    fits = lambda s, t: s not in way or t not in way or way[s][0] * way[t][0] + way[s][1] * way[t][1] > 0.5  # within 60 degrees
    pairs = [(0, far, s, t) for (s, t), far in shared(stops, lines).items() if fits(s, t)]
    for s in stops:
        x, y = cell(s)
        for t in (t for i in (-1, 0, 1) for j in (-1, 0, 1) for t in grid.get((x + i, y + j), ())):
            if "KCN".index(t[0]) < "KCN".index(s[0]) and (far := metres(stops[s], stops[t])) <= SAME and fits(s, t):
                pairs.append((1, far, s, t))
    root, has = {}, defaultdict(set)
    for *_, s, t in sorted(pairs):  # shared lines first, then the nearest; one sign of each company at a stop
        t = root.get(t, t)
        if s in root or s in has or s[0] in has[t] or t[0] == s[0]:
            continue
        root[s] = t
        has[t].add(s[0])
    return root


def build(stops, lines, box=BOX):
    inside = lambda s: s in stops and box[0] < stops[s][1] < box[2] and box[1] < stops[s][2] < box[3]
    lines = [(no, key, way) for no, key, at in lines if len(way := [s for s in at if inside(s)]) > 1]
    used = {s for *_, at in lines for s in at}
    stops = {s: v for s, v in stops.items() if s in used}
    root = together(stops, lines)
    ids = defaultdict(list)
    for s in stops:
        ids[root.get(s, s)].append(s)
    order = sorted(ids)
    number = {s: i for i, r in enumerate(order) for s in ids[r]}
    out = [["+".join(sorted(ids[r], key=lambda s: ("KCN".index(s[0]), s))), *stops[r], ""] for r in order]
    return table("Asia/Hong_Kong", out, [(no, key, [number[s] for s in at]) for no, key, at in lines])


def table(zone, stops, lines):
    """The file: stops [id, name, lon, lat, sign], lines (no, key, [places in the list of stops])"""
    out = [[i, name, round(lon * 1e5), round(lat * 1e5), sign] for i, name, lon, lat, sign in stops]
    lon, lat = [s[2] for s in out], [s[3] for s in out]
    return {
        "format": 1, "zone": zone, "until": 20991231, "days": [], "stops": out,
        "box": [round(v / 1e5, 2) for v in (min(lon) - 500, min(lat) - 500, max(lon) + 500, max(lat) + 500)],
        "lines": [{"no": no, "to": out[at[-1]][1], "route": key, "stops": at, "runs": [], "trips": [], "ids": []} for no, key, at in lines],
    }


def enough(made, before):
    """Each company must be there, and none may have lost half of its lines since the release before."""
    count = lambda t, co: sum(line["route"][0] == co for line in t["lines"])
    return all(count(made, co) > 0 and (not before or count(made, co) * 2 > count(before, co)) for co in "KCN")


def main(code, make, enough, server=None):
    """server: the name of a second file that make() returns, which only our server reads"""
    prev, out = map(pathlib.Path, sys.argv[1:])
    file = f"{code.lower()}.json"
    today = int(datetime.now(timezone.utc).strftime("%Y%m%d"))
    read = lambda name: json.loads((prev / name).read_text()) if (prev / name).exists() else None
    now = due({"areas": []}, read("index.json"), today)
    if now:  # hundreds of questions or more, so only when it is time
        t, second = make() if server else (make(), None)
        if not enough(t, read(file)):
            raise SystemExit("too much is missing: nothing is published")
        text = json.dumps(t, ensure_ascii=False, separators=(",", ":"))
        out.mkdir(parents=True, exist_ok=True)
        (out / file).write_text(text)
        if server:
            (out / server).write_text(json.dumps(second, ensure_ascii=False, separators=(",", ":")))
        area = {"name": code.lower(), "file": file, "box": t["box"], "until": t["until"], "live": False, "times": True, "bytes": len(text.encode())}
        attribution = json.loads((pathlib.Path(__file__).parent / "feeds.json").read_text())[code]["attribution"]
        (out / "index.json").write_text(json.dumps({"format": 1, "made": today, "attribution": attribution, "areas": [area]}, separators=(",", ":")))
        shared = sum("+" in s[0] for s in t["stops"])
        print(f"{len(t['stops'])} stops, {shared} of them shared, {len(t['lines'])} lines, {area['bytes']} bytes, box {t['box']}")
    print("a new release" if now else "no new release needed")
    if "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"due={str(now).lower()}\n")


if __name__ == "__main__":
    main("HK", lambda: build(*fetch()), enough)
