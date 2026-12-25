"""The bus stops and lines of London, ready to be a release:

    python3 bus/london.py <folder with the release before, may be empty> <out>

As for Hong Kong (hongkong.py): only stops and lines, and the app asks for the times. Everything comes from Transport
for London, which answers 50 questions a minute without a key and says how long to wait.
"""
import re
import sys
import urllib.error
from collections import defaultdict

from hongkong import get, main, table

TFL = "https://api.tfl.gov.uk"
BOX = [-0.9, 51.1, 0.6, 51.9]  # its buses go a little way out of London
FEWEST = 400  # lines, of some 670


def fetch(get=get):
    """-> stops {id: (name, lon, lat, sign)}, lines [(no, key, [stop ids])]. The server says "24:outbound:" for them all."""
    stops, lines = {}, []
    for line in sorted(get(f"{TFL}/Line/Mode/bus/Route?serviceTypes=Regular,Night"), key=lambda x: x["id"]):
        try:
            # The parameter also gives us an answer of our own: one kept for a browser can be XML
            a = get(f"{TFL}/Line/{line['id']}/Route/Sequence/all?excludeCrowding=true")
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            print(f"no stops for {line['id']}", file=sys.stderr)
            continue
        at = defaultdict(set)
        for part in a["stopPointSequences"]:
            for s in part["stopPoint"]:
                at[part["direction"]].add(s["id"])
                sign = s.get("stopLetter") or ""  # or an arrow, "->N", where the sign has no letter
                stops[s["id"]] = (" ".join(s["name"].split()), s["lon"], s["lat"], sign if re.fullmatch(r"[A-Z0-9]{1,3}", sign) else "")
        # Each way from end to end, without its direction: the one whose stops it calls at
        ways = defaultdict(list)
        for way in a["orderedLineRoutes"]:
            ids = [i for i in way["naptanIds"] if i in stops]
            if ids:
                ways[max(sorted(at), key=lambda d: sum(i in at[d] for i in ids))].append(ids)
        for to, all_ways in sorted(ways.items()):
            for n, ids in enumerate(sorted(all_ways, key=len, reverse=True), 1):  # the longest first: the app takes the first that fits
                lines.append((line["name"], f"{line['id']}:{to}:{n}", ids))
    return stops, lines


def build(stops, lines, box=BOX):
    inside = lambda s: box[0] < stops[s][1] < box[2] and box[1] < stops[s][2] < box[3]
    lines = [(no, key, way) for no, key, at in lines if len(way := [s for s in at if inside(s)]) > 1]
    used = sorted({s for *_, at in lines for s in at})
    number = {s: i for i, s in enumerate(used)}
    return table("Europe/London", [(s, *stops[s]) for s in used], [(no, key, [number[s] for s in at]) for no, key, at in lines])


def enough(made, before):
    count = lambda t: len({line["no"] for line in t["lines"]})
    return count(made) >= FEWEST and (not before or count(made) * 2 > count(before))


if __name__ == "__main__":
    main("GB", lambda: build(*fetch()), enough)
