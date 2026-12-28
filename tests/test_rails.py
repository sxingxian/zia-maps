import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "bus"))
from rails import WHERE, border, build, colour, halls, height, jobs, levels, lines_of, minutes, mirrors, read, said, sewn, ways_of

K = 1 / 111.32
# Along the equator, a kilometre between two nodes: a tram there and back, one that turns back early, a metro in pieces, a neighbour's, one not built yet
NODES = {i: (i, 0) for i in range(1, 9)} | {20: (-1, -1), 21: (20, -1), 22: (20, 1), 23: (-1, 1), 30: (50, 0), 31: (51, 0)}
NAMES = {1: "Ābele", 2: "Bērzs", 3: "Celtne", 4: "Dome", 5: "Ezers", 30: "Far", 31: "Away"}
ROUTES = [
    (100, "tram", {"ref": "5", "name": "Tram 5: Ābele => Dome", "duration": "00:12"}, [1, 2, 3, 4], [200]),
    (101, "tram", {"ref": "5", "name": "Tram 5: Dome => Ābele"}, [4, 3, 2, 1], [200]),
    (102, "tram", {"ref": "5", "name": "Tram 5: Ābele => Celtne"}, [1, 2, 3], [200]),
    (103, "subway", {"ref": "M1", "name": "Metro 1", "colour": "red", "interval": "3-6"}, [1, 3, 5], [201, 202]),
    (104, "tram", {"ref": "5", "name": "Other city"}, [30, 31], []),
    (105, "tram", {"ref": "9", "name": "Neighbour"}, [5, 998, 999], []),
    (106, "tram", {"ref": "7", "name": "Not yet", "state": "proposed"}, [1, 2], []),
]


def osm():
    out = ["<osm version='0.6'>"]
    tag = lambda **t: "".join(f"<tag k='{k.replace('__', '-')}' v='{v.replace('>', '&gt;')}'/>" for k, v in t.items())
    for i, (x, y) in NODES.items():
        out.append(f"<node id='{i}' version='1' lon='{x * K}' lat='{y * K}'>{tag(name=NAMES[i], railway='tram_stop') if i in NAMES else ''}</node>")
    for i, its in {200: [1, 2, 3, 4], 201: [1, 2, 3], 202: [6, 7], 300: [20, 21, 22, 23, 20]}.items():
        out.append(f"<way id='{i}' version='1'>{''.join(f'<nd ref={chr(39)}{n}{chr(39)}/>' for n in its)}</way>")
    for i, kind, t, stops, ways in ROUTES:
        members = "".join(f"<member type='node' ref='{n}' role='stop'/>" for n in stops) + "".join(f"<member type='way' ref='{w}' role=''/>" for w in ways)
        out.append(f"<relation id='{i}' version='1'>{members}{tag(type='route', route=kind, **t)}</relation>")
    out.append(f"<relation id='400' version='1'><member type='relation' ref='100' role=''/><member type='relation' ref='101' role=''/>{tag(type='route_master', route_master='tram', ref='5', name='Tram 5', colour='#0A0')}</relation>")
    out.append(f"<relation id='500' version='1'><member type='way' ref='300' role='outer'/>{tag(type='boundary', boundary='administrative', ISO3166__1='LV')}</relation></osm>")
    return "\n".join(out)


class Rails(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.file = str(pathlib.Path(cls.dir.name) / "few.osm")
        pathlib.Path(cls.file).write_text(osm(), encoding="utf-8")
        routes, codes, cls.doors, cls.gates = read(cls.file)
        cls.routes, cls.found = routes, build(routes, codes, border(cls.file, "LV"), None, cls.doors, cls.gates)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def test_only_the_lines_of_this_country_that_run(self):
        self.assertEqual({l["name"] for l in self.found["lines"]}, {"Tram 5", "Metro 1"})

    def test_there_and_back_share_a_track_and_shorter_trips_go(self):
        there, back = [l for l in self.found["lines"] if l["kind"] == "tram"]
        self.assertEqual((there["no"], there["colour"], back["line"]), ("5", "#00aa00", there["line"]))
        self.assertIn("road", there)
        self.assertEqual(self.found["lines"][back["as"]], there)
        self.assertEqual(there["stops"], back["stops"][::-1])

    def test_the_time_the_map_says_counts(self):
        there = next(l for l in self.found["lines"] if l["kind"] == "tram")
        self.assertEqual(there["secs"][-1], 12 * 60)

    def test_a_track_with_a_hole_comes_in_pieces(self):
        metro = next(l for l in self.found["lines"] if l["kind"] == "metro")
        self.assertEqual((len(metro["pieces"]), metro["every"], metro["colour"]), (2, [3, 6], "#e1251b"))

    def test_the_same_number_in_two_cities_is_two_lines(self):
        fives = [r for r in self.routes if r["ref"] == "5" and not r["master"]]
        self.assertEqual(len(lines_of(fives)), 2)

    def test_how_high_the_track_lies(self):
        self.assertEqual([height(t) for t in ({"layer": "-3", "tunnel": "yes"}, {"tunnel": "yes"}, {"bridge": "viaduct"}, {"layer": "-2;-1"}, {"layer": "x"}, {})], [-3, -1, 1, -2, 0, 0])

    def test_a_stop_takes_the_nearest_track_and_platform(self):
        route = {"levels": [([(0, 0), (K, 0)], -2), ([(K, 0), (2 * K, 0)], 0)], "plats": [((0, .001 * K), "3")]}
        self.assertEqual(levels(route, [(0, 0), (1.9 * K, 0)]), {"deep": [-2, 0], "plats": ["3", ""]})
        self.assertEqual(levels({"levels": [([(0, 0), (K, 0)], 0)], "plats": []}, [(0, 0)]), {})

    def test_exits_and_the_hall_go_to_the_nearest_station(self):
        stations = [["Dome", 0, 0, [], []], ["Ezers", 1000, 0, [["C", 1001, 0, ""]], []]]
        halls(stations, [("B", (0, .001), "Dome"), ("A2", (0, .001), "Old Street"), ("", (0, 0), "No letter"), ("Z", (.5, .5), "Far")], [((0, 0), -1), ((0, 0), -1), ((0, 0), 0)])
        self.assertEqual(stations, [["Dome", 0, 0, [["A2", 0, 100, "Old Street"], ["B", 0, 100, ""]], [], -1], ["Ezers", 1000, 0, [["C", 1001, 0, ""]], []]])

    def test_a_branch_stays(self):
        way = lambda i, names: {"id": i, "whole": True, "stops": [(n, (0, 0)) for n in names]}
        self.assertEqual([r["id"] for r in ways_of([way(1, "ABCDE"), way(2, "ABC"), way(3, "ABXY")])], [1, 3])

    def test_minutes_and_colours(self):
        self.assertEqual([minutes(x) for x in ("00:05", "7", "10-4", "often", "", "00:00")], [[5, 5], [7, 7], [4, 10], None, None, None])
        self.assertEqual([colour(x, "tram") for x in ("#ABC", "Red", "javascript:", None)], ["#aabbcc", "#e1251b", "#748477", "#748477"])

    def test_names_are_read_by_our_letters(self):
        class T(dict):
            __iter__ = lambda self: iter(type("x", (), {"k": k, "v": v}) for k, v in self.items())
        self.assertEqual([said(T(t)) for t in ({"name": "München", "name:en": "Munich"}, {"name": "Арбатская", "name:en": "Arbatskaya"}, {"name": "渋谷", "name:ja-Latn": "Shibuya"}, {"name": "沙田 Sha Tin"}, {"name": "渋谷"})],
                         ["München", "Arbatskaya", "Shibuya", "Sha Tin", "渋谷"])

    def test_tracks_are_sewn_together(self):
        a, b, c, d = (0, 0), (1, 0), (2, 0), (3, 0)
        self.assertEqual(sorted(len(w) for w in sewn([[a, b], [c, b], [c, d], [(9, 9), (8, 8)]])), [2, 4])

    def test_every_country_is_downloaded_once(self):
        self.assertEqual(sorted(c for j in jobs() for c in j["codes"].split()), sorted(WHERE))
        self.assertEqual(len({j["from"] for j in jobs()}), len(jobs()))

    def test_the_mirror_spells_and_groups_them_its_own_way(self):
        self.assertEqual(mirrors(["QA", "SA", "AE"]), ["asia/qatar", "asia/saudi_arabia", "asia/united_arab_emirates"])
        self.assertEqual([mirrors([c])[0] for c in ("CZ", "AU", "MY", "RU", "KR")], ["europe/czech_republic", "oceania/australia", "asia/malaysia", "russia", "asia/south_korea"])


if __name__ == "__main__":
    unittest.main()
