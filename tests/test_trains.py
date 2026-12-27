import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "bus"))
from trains import COUNTRIES, LINES, along, build, fill, further, join, plain, said, whole

K = 1 / 111.32  # a kilometre at the equator, in degrees
at = lambda x, y=0: (x * K, y * K)
STOPS = [("A", at(0)), ("B", at(1)), ("C", at(3))]
both = lambda ref, stops, track: [(1, ref, "#112233", stops, track), (2, ref, "#112233", stops[::-1], track and track[::-1])]
REST = [r for ref in LINES if ref not in ("NEL", "CCL") for r in both(ref, STOPS, None)]
EXITS = [("A MRT STATION", "A", at(0, .1)), ("B MRT STATION", "B", at(1, .1)), ("C MRT STATION", "C", at(3, .1))]
RING = [("P", at(0, 0)), ("Q", at(1, 0)), ("R", at(1, 1)), ("S", at(0, 1))]


class Trains(unittest.TestCase):
    def make(self, nel=None, ccl=None, exits=EXITS):
        ring = [(n, p, q) for (n, _), (p, q) in zip(RING, [p for _, p in RING])]
        more = [(f"{n} MRT STATION", "A", (p, q)) for n, p, q in ring]
        return build(both("NEL", STOPS, [at(0), at(3)]) + both("CCL", RING, [p for _, p in RING]) + REST if nel is None else nel, {"A": [(at(0), "NE1")]}, exits + more)

    def test_stops_times_exits_and_codes(self):
        found, wrong = self.make()
        self.assertEqual(wrong, [])
        a = found["stations"][0]
        self.assertEqual((a[0], a[3], a[4]), ("A", [["A", 0, 90]], ["NE1"]))
        line = next(l for l in found["lines"] if l["no"] == "NE")
        self.assertEqual([found["stations"][s][0] for s in line["stops"]], ["A", "B", "C"])
        self.assertEqual(line["secs"], [0, 103, 264])  # 45 s a stop, and 62 km/h
        self.assertIn("road", line)

    def test_a_loop_is_ridden_over_its_beginning(self):
        found, _ = self.make()
        line = next(l for l in found["lines"] if l["no"] == "CC")
        self.assertEqual([found["stations"][s][0] for s in line["stops"]], list("PQRSPQRS"))
        self.assertEqual(line["secs"], sorted(line["secs"]))

    def test_a_track_mapped_backwards_or_missing_comes_from_the_other_way(self):
        track = [p for _, p in RING]
        ccl = [(1, "CCL", "", RING, track[::-1]), (2, "CCL", "", RING[::-1], None)]
        found, _ = build(ccl, {}, [])
        self.assertTrue(all("road" in l for l in found["lines"]))

    def test_nothing_is_published_when_lta_knows_a_station_the_map_does_not(self):
        _, wrong = self.make(exits=EXITS + [("D MRT STATION", "A", at(9))])
        self.assertEqual(wrong, ["D MRT STATION is on no line"])

    def test_nothing_is_published_without_the_way_back(self):
        _, wrong = self.make(nel=[(1, "NEL", "", STOPS, None)])
        self.assertIn("NEL does not go both ways", wrong)

    def test_far_platforms_are_two_stations(self):
        far = [(1, "NEL", "", STOPS, None), (2, "NEL", "", [("A", at(.4)), *STOPS[1:]][::-1], None)]
        found, _ = self.make(nel=far)
        self.assertEqual([s[0] for s in found["stations"]], ["A", "B", "C", "A"])

    def test_pieces_of_track_are_turned_the_way_the_train_goes(self):
        self.assertEqual(join([[at(1), at(0)], [at(2), at(1)]]), [at(0), at(1), at(1), at(2)])
        self.assertEqual(join([[at(0), at(1)], [at(1, 1), at(2), at(1), at(1, 1)]]), [at(0), at(1), at(1), at(1, 1), at(2), at(1)])
        self.assertIsNone(join([[at(0), at(1)], [at(3), at(4)]]))

    def test_names_and_a_track_that_is_not_theirs(self):
        self.assertEqual([plain(x) for x in ("Tampines (DT32)", "Sengkang - West Loop Clockwise", "one-north")], ["Tampines", "Sengkang", "one-north"])
        self.assertIsNone(along(fill([at(0), at(1)]), [at(0), at(3)]))

    def test_trains_that_go_only_a_part_are_left_out(self):
        part, branch = (3, "TWL", "", STOPS[:2], None), (4, "TWL", "", [*STOPS[:2], ("D", at(1, 2))], None)
        self.assertEqual([r[0] for r in whole(both("TWL", STOPS, None) + [part, branch])], [1, 2, 4])

    def test_another_country_has_its_own_waits_and_exits(self):
        lines = {k: v for k, v in COUNTRIES["HK"]["lines"].items()}
        ends = [("A", at(0)), ("LOHAS Park", at(2))]
        rest = [r for ref in lines if ref != "TKL" for r in both(ref, STOPS, None)]
        found, wrong = build(both("TKL", STOPS, None) + [(3, "TKL", "", ends, None)] + rest, {}, [("A", "A1", at(0, .1)), ("B", "", at(1, .1)), ("C", "C", at(3, .1)), ("LOHAS Park", "A", at(2, .1)), ("A", "Z", at(50))], "HK")
        self.assertEqual(wrong, [])
        self.assertEqual({(tuple(l["every"]), l["from"]) for l in found["lines"] if l["id"] == "TKL"}, {((3, 5), 360), ((7, 12), 360)})
        self.assertEqual(found["stations"][0][3], [["A1", 0, 90]])  # not the one of another A, far away

    def test_a_line_the_map_knows_one_way_only_goes_back_the_same_way(self):
        names = [r for r in COUNTRIES["TW"]["lines"] if r != "BL"]
        cut = (2, "BL", "orange", [STOPS[0]], None)
        found, wrong = build([(1, "BL", "orange", STOPS, None), cut] + [r for ref in names for r in both(ref, STOPS, None)], {}, [("A", "1", at(0, .1)), ("B", "2", at(1, .1)), ("C", "3", at(3, .1))], "TW")
        self.assertEqual(wrong, [])
        name = lambda s: found["stations"][s][0]
        bl = [l for l in found["lines"] if l["id"] == "BL"]
        self.assertEqual(sorted("".join(map(name, l["stops"])) for l in bl), ["ABC", "CBA"])
        self.assertEqual({l["colour"] for l in bl}, {"#f8b61c"})  # phones read numbers only

    def test_names_as_people_say_them(self):
        self.assertEqual([plain("Damansara Damai MRT Station"), plain("Raja UdaRaja Uda"), plain("Taipei Main Station"), plain("Tampines (DT32)")], ["Damansara Damai", "Raja Uda", "Taipei Main Station", "Tampines"])

    def test_a_line_that_was_made_longer_goes_on_both_ways(self):
        more = [("D", at(4)), ("E", at(5))]
        track = [at(0), at(3)]
        for t in (track, track[::-1]):  # some are mapped backwards
            there = further(1, "DTL", "", STOPS, t, "C", more)
            self.assertEqual(("".join(n for n, _ in there[3]), there[4]), ("ABCDE", [at(0), at(3), at(4), at(5)]))
            back = further(2, "DTL", "", STOPS[::-1], t, "C", more)
            self.assertEqual(("".join(n for n, _ in back[3]), back[4]), ("EDCBA", [at(5), at(4), at(3), at(0)]))
        self.assertEqual(further(1, "DTL", "", STOPS, track, "B", more)[3:], (STOPS, track))  # the map has it by now

    def test_names_in_two_scripts(self):
        self.assertEqual([said({"name": "沙田 Sha Tin"}), said({"name": "x", "name:en": "Sha Tin"}), said({"name": "沙田"})], ["Sha Tin", "Sha Tin", "沙田"])


if __name__ == "__main__":
    unittest.main()
