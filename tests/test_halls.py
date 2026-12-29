import collections
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "bus"))
from shapely.geometry import LineString, box, mapping  # noqa: E402
from halls_hongkong import line_of, station, straight  # noqa: E402

K = 1 / 111320  # a metre, near the equator


class Halls(unittest.TestCase):
    def test_lines_and_corners(self):
        assert [line_of(x) for x in ("South Island", "Island", "End of the Tseung Kwan O Line", "")] == ["SIL", "ISL", "TKL", ""]
        assert sorted(round(s.length) for s in straight(LineString([(0, 0), (50, 0), (50, 5), (0, 5), (0, 0)]))) == [5, 5, 50, 50]

    def test_a_small_station(self):
        """A hall over one platform with a track on each side, and an escalator between them."""
        area = lambda *b: mapping(box(*(v * K for v in b)))
        of = lambda g, **p: {"geometry": g, "properties": p}
        dot = lambda x, y: {"type": "Point", "coordinates": [x * K, y * K]}
        level = lambda i, z, n, g: of(g, level_id=i, level_z_value=z, level_short_name_en=n, level_name_en=f"{n} Level")
        unit = lambda i, kind, g, section="paidarea", name="": of(g, level_id=i, unit_category=kind, unit_name_en=name, section_category=section, unit_id=f"{i}{kind}{g['coordinates'][0][0]}")
        say = lambda i, kind, name, x, y: of(dot(x, y), level_id=i, amenity_category=kind, amenity_name_en=name, unit_id="")
        feats = collections.defaultdict(list, bbox=[-100 * K, -20 * K, 100 * K, 20 * K], shops={},
                                        level_polygon=[level("c", 6, "C", area(-40, -9, 40, 9)), level("p", 0, "P", area(-90, -9, 90, 9))],
                                        unit_polygon=[unit("c", "walkway", area(-40, -9, 0, 9), "ticketing"), unit("c", "walkway", area(0, -9, 40, 9)), unit("c", "escalator", area(10, -1, 15, 1)), unit("p", "escalator", area(15, -1, 22, 1)),
                                                      unit("p", "platform", area(-90, -5, 90, 5)), unit("p", "unspecified", area(-90, 5, 90, 9), name="railway track"), unit("p", "unspecified", area(-90, -9, 90, -5), name="railway track")],
                                        amenity_point=[say("p", "platform", "Platform 1  Island Line to Chai Wan", 0, 4), say("p", "platform", "Platform 2 End of the Island Line", 0, -4), say("c", "faregate", "Entry gate", 0, 2), say("c", "entry", "Exit A1", -40, 0)])
        notes = []
        got = station("Small", feats, notes)
        assert notes == []
        hall, trains = got["floors"]
        assert [hall["no"], hall["y"], trains["no"], trains["y"]] == ["C", 60, "P", 0]
        assert sorted((p[0], p[1], p[2], round(p[3][2] - p[3][0], -2)) for p in trains["plats"]) == [("1", "ISL", ["Chai Wan"], 1800), ("2", "ISL", [], 1800)]
        assert all(abs(abs(p[4][1]) - abs(p[3][1]) - 16) <= 1 for p in trains["plats"])  # the track lies outside
        assert [r[0] for r in hall["parts"][0]["rail"]] == [1] and hall["parts"][0]["exits"][0][0] == "A1"
        assert len(got["runs"]) == 1 and got["runs"][0][0] == 0 and got["runs"][0][6] == 0 and got["runs"][0][8] == 1
        assert len(hall["parts"][0]["wells"]) == 1
