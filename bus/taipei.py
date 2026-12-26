"""The bus stops and lines of Taipei and New Taipei, ready to be a release:

    python3 bus/taipei.py <folder with the release before, may be empty> <out>

As for Hong Kong (hongkong.py): only stops and lines, and the app asks for the times. The two cities share one centre,
which publishes them in two sets of files with the same numbers for places, without a key.

A sign has a number of its own for every line that stops there. Phones only need the place, so what is behind each
place goes into a second file, at.json, for our server:
    {"format": 1, "lines": [["BL38", "16487:0"], ...], "at": {"<place>": [sign, line, sign, line, ...]}}
"""
import gzip
import json
import re
import sys
import unicodedata
import urllib.request
from collections import Counter, defaultdict

from hongkong import main, table

FROM = "https://tcgbusfs.blob.core.windows.net"
CITIES = {"blobbus": 300, "ntpcbus": 450}  # Taipei and New Taipei, with the fewest lines each must have, of some 416 and 640
BOX = [121.2, 24.6, 122.1, 25.4]
MOST = 64 * 1024 * 1024
WORDS = [(r"\s*metro bus", ""), (r"\s*\(?shuttle\)?", "-S"), (r"\s*express", "-X"), (r"\s*exp\.", "-X"), (r"\s*night", "-N"), (r"\s*sub\.?(?![a-z])", "-Sub"), (r"\s*weekdays?", "-Wk")]


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"user-agent": "bus-stops-builder/1.0"}), timeout=60) as r:
        body = gzip.GzipFile(fileobj=r).read(MOST + 1)
    if len(body) > MOST:
        raise ValueError("answer too big")
    return json.loads(body.decode("utf-8-sig"))["BusInfo"]


COLOURS = str.maketrans({"紅": "R", "藍": "BL", "綠": "G", "棕": "BR", "橘": "O", "小": "S"})  # as the cities write them in English


def plain(name):
    """One kind of bracket and one kind of space."""
    return " ".join(re.sub(r"(?<=\w)\(", " (", unicodedata.normalize("NFKC", name)).split())


def number(name):
    """What fits on a sign of 10 letters: "265Shuttle" -> "265-S", "605Xintaiwu" -> "605-Xintai", "Nanhuan Metro Bus" -> "Nanhuan"."""
    for word, short in WORDS:
        name = re.sub(word, short, name, flags=re.I)
    name = re.sub(r"\(.*?\)", "", name)
    parts = re.findall(r"[A-Za-z0-9]+", re.sub(r"(?<=\d)(?=[A-Za-z][a-z]{2})", "-", name))
    out = ""
    for p in parts:
        longer = f"{out}-{p}" if out else p
        if len(longer) > 10:
            if len(out) < 8 and re.search(r"\d", out):  # not only "605", which is another line
                out = longer[:10]
            break
        out = longer
    return out or "".join(parts)[:10]


def fetch(get=get, cities=CITIES):
    """-> places {id: (name, lon, lat)}, lines [(no, key, [(sign, place)])]. The key is "<line>:<way>", as in the times."""
    names, at, lines = defaultdict(Counter), {}, []
    for city, fewest in cities.items():
        called = {r["Id"]: number(r["nameEn"] or "") or number(r["nameZh"].translate(COLOURS)) or str(r["Id"]) for r in get(f"{FROM}/{city}/GetRoute.gz")}
        if len(called) < fewest:
            raise SystemExit(f"{city} has only {len(called)} lines: nothing is published")
        ways = defaultdict(list)
        for s in get(f"{FROM}/{city}/GetStop.gz"):
            place = str(s["stopLocationId"])
            names[place][plain(s["nameEn"] or s["nameZh"])] += 1
            at.setdefault(place, (float(s["longitude"]), float(s["latitude"])))
            ways[s["routeId"], s["goBack"]].append((s["seqNo"], s["Id"], place))
        lines += [(called[r], f"{r}:{way}", [(sign, place) for _, sign, place in sorted(all_)]) for (r, way), all_ in sorted(ways.items()) if r in called]
    # the same place is written in several ways: the one most lines use
    return {p: (max(sorted(n), key=n.get), *at[p]) for p, n in names.items()}, lines


def build(places, lines, box=BOX):
    """-> the file for phones, and the one for our server"""
    inside = lambda p: box[0] < places[p][1] < box[2] and box[1] < places[p][2] < box[3]
    lines = [(no, key, way) for no, key, all_ in lines if len(way := [s for s in all_ if inside(s[1])]) > 1]
    used = sorted({p for *_, way in lines for _, p in way}, key=int)
    place = {p: i for i, p in enumerate(used)}
    at = defaultdict(list)
    for i, (_, _, way) in enumerate(lines):
        for sign, p in way:
            at[p] += [sign, i]
    return (table("Asia/Taipei", [(p, *places[p], "") for p in used], [(no, key, [place[p] for _, p in way]) for no, key, way in lines]),
            {"format": 1, "lines": [[no, key] for no, key, _ in lines], "at": at})


def enough(made, before):
    """Not half of what there was. fetch() looks whether a city is missing."""
    return bool(made["lines"]) and (not before or len(made["lines"]) * 2 > len(before["lines"]))


if __name__ == "__main__":
    main("TW", lambda: build(*fetch()), enough, "at.json")
