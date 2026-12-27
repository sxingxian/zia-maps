"""Stations and bus stops, for the signs on the map: where each is, and what it is called.

A station: [name, x, y, [[code, colour], ...]], the codes of its lines where the map has them with a colour ("NS17"); it is in
the entry of its area tile, so that it can show from further up. A bus stop: [name, x, y], in the entry of its street tile.

A station that is not open yet is often tagged like any other. No train passes it, so only those beside a working track count,
and not those said to be planned or being built, or whose note gives a later year.
"""
import re
from datetime import date

from shapely import STRtree
from shapely.geometry import Point

ONE = 400  # metres between the platforms of one station
PAIR = 12  # one bus stop mapped twice; the one across the road is further off
NAME = 60
TRACKS = ("rail", "subway", "light_rail", "monorail", "tram", "narrow_gauge", "funicular", "preserved")  # not those being built
BESIDE = 150  # metres from the middle of a station to its track
ASIDE = ("disused", "abandoned", "proposed", "construction")
OPENS = re.compile(r"\bopen\w*\b.*?\b(20\d\d)\b", re.I | re.S)  # "Opening date: around 2029", said in a note


def called(t):
    return " ".join((t.get("name:en") or t.get("name") or "").split())[:NAME]


class Stops:
    def __init__(self):
        self.stations, self.buses, self.tracks = [], [], []

    def add(self, t, x, y):
        """A point on the map, or the middle of an area."""
        opens = OPENS.search(t.get("note") or "")
        if any(t.get(k) in ("yes", "1", "station") or t.get(f"{k}:railway") == "station" for k in ASIDE) or opens and int(opens[1]) > date.today().year:
            return
        name = called(t)
        if t.get("railway") in ("station", "halt") and name and t.get("station") != "miniature":
            codes = [c.strip()[:6] for c in (t.get("ref") or "").split(";")]
            colours = [c.strip().lower() for c in (t.get("ref:colour") or t.get("colour") or "").split(";")]
            whole = len(codes) == len(colours) and all(re.fullmatch("#[0-9a-f]{6}", c) for c in colours) and all(codes)
            self.stations.append((name, x, y, list(zip(codes, colours)) if whole else []))
        elif t.get("highway") == "bus_stop":
            self.buses.append((name, x, y))

    def settle(self):
        """{"stations", "stops"}: each once, however often it is mapped."""
        out = {"stations": [], "stops": []}
        tracks = STRtree(self.tracks)
        self.stations = [s for s in self.stations if len(tracks.query(Point(s[1], s[2]), predicate="dwithin", distance=BESIDE))]
        for kind, all_, reach in (("stations", self.stations, ONE), ("stops", self.buses, PAIR)):
            all_ = sorted(all_, key=lambda s: (not s[0], s[1], s[2]))  # the named ones first, and the same in every region
            tree, gone = STRtree([Point(s[1], s[2]) for s in all_]), set()
            for i, s in enumerate(all_):
                if i in gone:
                    continue
                same = [int(k) for k in tree.query(Point(s[1], s[2]), predicate="dwithin", distance=reach)
                        if k not in gone and (kind == "stops" or all_[k][0].casefold() == s[0].casefold())]
                gone.update(same)
                rec = [s[0], round(s[1], 1), round(s[2], 1)]
                if kind == "stations":
                    same = [k for k in same if all_[k][3]] or same  # the ones with a code are the ones in use
                    n = len(same)  # a change of lines: in the middle of its platforms
                    codes = sorted({tuple(c) for k in same for c in all_[k][3]})
                    rec = [s[0], round(sum(all_[k][1] for k in same) / n, 1), round(sum(all_[k][2] for k in same) / n, 1), [list(c) for c in codes]]
                out[kind].append(rec)
        return out


def inside(all_, i, j, size):
    """Those in a tile."""
    return [s for s in all_ if i * size <= s[1] < (i + 1) * size and j * size <= s[2] < (j + 1) * size]
