import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "bus"))
from lines import chain, encode, thin

M = 1 / 111320  # a metre at the equator, in degrees
AT = {1: (0, 0), 2: (100, 0), 3: (200, 0), 4: (220, 20), 5: (240, 0), 6: (220, -20), 7: (340, 0), 8: (900, 0), 9: (5000, 0), 10: (5100, 0), 11: (9000, 0)}
way = lambda *nodes: [(n, AT[n][0] * M, AT[n][1] * M) for n in nodes]
metres = lambda points: [(round(x / M), round(y / M)) for x, y in points]


class Lines(unittest.TestCase):
    def test_pieces_are_turned_the_way_the_bus_drives(self):
        self.assertEqual(metres(chain([way(2, 1), way(3, 2)])), [AT[1], AT[2], AT[3]])

    def test_a_roundabout_is_driven_only_as_far_as_the_exit(self):
        ring = way(5, 4, 3, 6, 5)
        self.assertEqual(metres(chain([way(2, 3), ring, way(5, 7)])), [AT[2], AT[3], AT[6], AT[5], AT[7]])

    def test_a_line_with_a_hole_is_left_out(self):
        self.assertIsNone(chain([way(1, 2), way(7, 8)]))  # half of it is missing
        self.assertIsNone(chain([way(1, 7), way(9, 11)]))

    def test_a_small_hole_is_crossed(self):
        self.assertEqual(metres(chain([way(1, 9), way(10, 11)])), [AT[1], AT[9], AT[10], AT[11]])

    def test_straight_pieces_need_only_their_ends(self):
        self.assertEqual(metres(thin([(x * M, y * M) for x, y in [(0, 0), (50, 1), (100, 0), (100, 80)]])), [(0, 0), (100, 0), (100, 80)])

    def test_the_format_the_app_reads(self):
        self.assertEqual(encode([(-120.2, 38.5), (-120.95, 40.7), (-126.453, 43.252)]), "_p~iF~ps|U_ulLnnqC_mqNvxq`@")


if __name__ == "__main__":
    unittest.main()
