"""Metro stations under the ground are not drawn as buildings, and their entrances are low roofs."""
import os
import sys
import unittest

from shapely.geometry import box

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pipeline"))
from geo import Doors, buried, entrance

STATION = {"building": "train_station"}


class Stations(unittest.TestCase):
    def test_under_the_ground(self):
        for t in ({**STATION, "location": "underground", "layer": "-1"}, {"building": "yes", "location": "underground"},
                  {**STATION, "layer": "-1", "building:levels": "0", "building:levels:underground": "3"},
                  {"building": "parking", "layer": "-1", "building:levels:underground": "1"},
                  {**STATION, "railway": "station", "layer": "-2"}):
            self.assertTrue(buried(t), t)

    def test_above_it(self):  # as mapped in Singapore and Hong Kong: below a bridge, or down a slope
        for t in (STATION, {**STATION, "layer": "-1", "location": "surface"}, {**STATION, "layer": "-1", "railway": "station"},
                  {"building": "house", "layer": "-2"}, {"building": "apartments", "location": "podium", "layer": "-1"},
                  {"building": "parking", "layer": "-1", "building:levels": "5"}, {"building": "yes", "building:levels": "0"}, {"building": "yes", "layer": "x"}):
            self.assertFalse(buried(t), t)

    def test_entrances(self):
        self.assertEqual(entrance(STATION, 600), 4.5)
        self.assertEqual(entrance({**STATION, "height": "6", "building:levels": "1"}, 200), 6)
        for t, area in (({**STATION, "layer": "1"}, 600), ({**STATION, "railway": "station"}, 600), (STATION, 4000), ({**STATION, "building:levels": "2"}, 600),
                        ({**STATION, "height": "15"}, 200), ({"building": "retail"}, 100)):
            self.assertIsNone(entrance(t, area), t)

    def test_a_door_beside_the_building(self):
        doors = Doors()
        doors.add(-49, 12)
        self.assertTrue(doors.by(box(-40, 0, -20, 20)))
        self.assertFalse(doors.by(box(-30, 0, -10, 20)))
        self.assertFalse(Doors().by(box(0, 0, 9, 9)))


if __name__ == "__main__":
    unittest.main()
