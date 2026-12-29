"""Gives the stations of London's Underground and DLR the number that Transport for London knows them by, for the app to ask for the next trains:

    python bus/rails_london.py out/gb.json

A station of both has two numbers. They stand where other cities have the codes of a station.
"""
import json
import pathlib
import re
import sys

from hongkong import get
from lines import metres

URL = "https://api.tfl.gov.uk/StopPoint/Mode/tube,dlr"
BOX = [-0.7, 51.35, 0.3, 51.75]
FEWEST = 280  # stations with a number, of some 315


def plain(name):
    name = re.sub(r"\(.*?\)|\b(underground|dlr|station)\b", " ", name.lower().replace("&", "and"))
    return " ".join(re.sub(r"['’.]", "", name).replace("-", " ").split())


def mode(way):
    return "dlr" if way["name"] == "DLR" else "tube" if way["kind"] == "metro" and way["name"].endswith(" line") else None


def numbered(rails, stops):
    """Puts the numbers in; how many stations got one."""
    known = {m: [(plain(s["commonName"]), (s["lon"], s["lat"]), s["naptanId"]) for s in stops if m in s["modes"] and s["naptanId"].startswith(sign)] for m, sign in (("tube", "940GZZLU"), ("dlr", "940GZZDL"))}
    found = {}
    for way in rails["lines"]:
        m = mode(way)
        for i in way["stops"] if m else ():
            name, x, y = rails["stations"][i][:3]
            at = x / 1e5, y / 1e5
            if (i, m) in found or not (BOX[0] < at[0] < BOX[2] and BOX[1] < at[1] < BOX[3]):
                continue
            near = sorted((metres(at, p), n != plain(name), k) for n, p, k in known[m])
            same = [k for d, other, k in near if d < 700 and not other] or [k for d, _, k in near if d < 200]
            found[i, m] = same[0] if same else None
    for (i, _), k in sorted(found.items()):
        if k:
            rails["stations"][i][4] = sorted({*rails["stations"][i][4], k})
    without = sorted({rails["stations"][i][0] for (i, _), k in found.items() if not k})
    print(f"London: {sum(map(bool, found.values()))} stations with a number; without: {', '.join(without) or 'none'}")
    return sum(map(bool, found.values()))


if __name__ == "__main__":
    file = pathlib.Path(sys.argv[1])
    rails = json.loads(file.read_text(encoding="utf-8"))
    if numbered(rails, get(URL)["stopPoints"]) < FEWEST:
        sys.exit("too few stations of London have a number")
    file.write_text(json.dumps(rails, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
