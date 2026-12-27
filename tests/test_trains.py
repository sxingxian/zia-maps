import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "bus"))
from trains import LINES, along, build, fill, join, plain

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


if __name__ == "__main__":
    unittest.main()
